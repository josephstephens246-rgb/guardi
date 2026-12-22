# Guardi - auto-moderation bot for the Cyan server
"""
Cyan AutoMod - automatic moderation bot for the Cyan Discord server.
Single-file discord.py 2.x bot. All settings live in config.py.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import logging
import os
import re
import sqlite3
import time
import unicodedata
from collections import defaultdict, deque
from dataclasses import dataclass
from typing import Iterable, Optional

import discord
from discord import app_commands
from discord.ext import tasks

import config

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("cyan-automod")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, config.DATABASE_FILE)


# =====================================================================
#  DETECTORS (pure functions - easy to test, no Discord connection needed)
# =====================================================================

LEET_TABLE = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s", "!": "i"})
ZERO_WIDTH = re.compile("[\u200b\u200c\u200d\u2060\ufeff]")


def normalize(text: str) -> str:
    """Lowercase, strip accents/zero-width chars, undo simple leetspeak."""
    text = ZERO_WIDTH.sub("", text or "")
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = text.lower().translate(LEET_TABLE)
    return text


def _phrase_regex(phrase: str) -> re.Pattern:
    """Whole-word match that also tolerates spaces/dots between letters (f.u.c.k)."""
    p = normalize(phrase).strip()
    if " " in p or not p.isalpha():
        body = r"\s+".join(re.escape(w) for w in p.split())
    else:
        body = r"[\s.\-_*]*".join(re.escape(c) for c in p)
    return re.compile(r"(?<![a-z0-9])" + body + r"(?![a-z0-9])")


_REGEX_CACHE: dict[str, re.Pattern] = {}


def find_phrases(text: str, phrases: Iterable[str]) -> list[str]:
    """Return the phrases from the list that appear in text (whole words)."""
    norm = normalize(text)
    hits = []
    for ph in phrases:
        if not ph or not ph.strip() or ph.strip().startswith("PUT_A_"):
            continue  # skip empty entries and the unfilled placeholder
        rx = _REGEX_CACHE.get(ph)
        if rx is None:
            rx = _phrase_regex(ph)
            _REGEX_CACHE[ph] = rx
        if rx.search(norm):
            hits.append(ph)
    return hits


URL_RE = re.compile(r"(?:https?://|www\.)[^\s<>]+", re.I)
INVITE_RE = re.compile(
    r"(?:https?://)?(?:www\.)?(?:discord\.gg|discord(?:app)?\.com/invite|discord\.me|dsc\.gg|invite\.gg)/[a-z0-9\-]+",
    re.I,
)
CUSTOM_EMOJI_RE = re.compile(r"<a?:\w+:\d+>")
UNICODE_EMOJI_RE = re.compile(
    "[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0001F1E6-\U0001F1FF\U00002B00-\U00002BFF\U00002300-\U000023FF]"
)
VOWELS = set("aeiouy")


def has_invite(text: str) -> bool:
    return bool(INVITE_RE.search(text or ""))


def find_promo_links(text: str, domains: Iterable[str]) -> list[str]:
    found = []
    for url in URL_RE.findall(text or ""):
        host = re.sub(r"^(?:https?://)?(?:www\.|m\.)?", "", url.lower()).split("/")[0]
        for d in domains:
            if host == d or host.endswith("." + d):
                found.append(url)
                break
    return found


def has_link(text: str) -> bool:
    return bool(URL_RE.search(text or "")) or has_invite(text)


def count_emojis(text: str) -> int:
    text = text or ""
    custom = len(CUSTOM_EMOJI_RE.findall(text))
    plain = CUSTOM_EMOJI_RE.sub("", text)
    uni = len(UNICODE_EMOJI_RE.findall(plain))
    return custom + uni


def caps_percent(text: str) -> float:
    letters = [c for c in CUSTOM_EMOJI_RE.sub("", URL_RE.sub("", text or "")) if c.isalpha()]
    if not letters:
        return 0.0
    return 100.0 * sum(1 for c in letters if c.isupper()) / len(letters)


def is_caps_abuse(text: str, min_length: int, max_percent: float) -> bool:
    letters = [c for c in CUSTOM_EMOJI_RE.sub("", URL_RE.sub("", text or "")) if c.isalpha()]
    return len(letters) >= min_length and caps_percent(text) > max_percent


def is_wall_of_text(text: str, max_length: int, max_lines: int) -> bool:
    text = text or ""
    return len(text) > max_length or text.count("\n") + 1 > max_lines


def _max_consonant_run(word: str) -> int:
    best = run = 0
    for c in word:
        if c.isalpha() and c not in VOWELS:
            run += 1
            best = max(best, run)
        else:
            run = 0
    return best


KEYBOARD_ROWS = ("qwertyuiop", "asdfghjkl", "zxcvbnm", "1234567890")
# Real English words that look "vowel-poor" and would otherwise be flagged.
GIBBERISH_WHITELIST = {
    "strength", "strengths", "strengthen", "stretch", "stretched", "sketch", "sketchy", "stretchy",
    "lengths", "rhythm", "rhythms", "twelfths", "syzygy",
}


def _keyboard_row_run(word: str) -> int:
    """Longest stretch of letters typed by sliding along one keyboard row (asdfgh, lkjhg)."""
    best = 1
    for row in KEYBOARD_ROWS:
        for direction in (row, row[::-1]):
            run = 1
            for a, b in zip(word, word[1:]):
                if a in direction and b in direction and direction.index(b) - direction.index(a) in (0, 1):
                    run += 1
                    best = max(best, run)
                else:
                    run = 1
    return best


def gibberish_words(text: str, min_len: int, min_vowel_ratio: float, max_consonant_run: int) -> list[str]:
    """Keyboard-mash / unreadable words.

    A word counts as gibberish when it is long enough and either:
      * it slides along a keyboard row (asdfghj, qwertyu), or
      * it repeats the same 1-3 letters (asasasas, jajajaja), or
      * it has no vowels at all, or
      * it has a very long consonant run AND few vowels.
    """
    text = URL_RE.sub(" ", CUSTOM_EMOJI_RE.sub(" ", text or ""))
    bad = []
    for raw in re.findall(r"[A-Za-z]+", text):
        w = raw.lower()
        if len(w) < min_len or w in GIBBERISH_WHITELIST:
            continue
        vowels = sum(1 for c in w if c in VOWELS)
        ratio = vowels / len(w)
        if _keyboard_row_run(w) >= 5:
            bad.append(raw)
        elif len(set(w)) <= 3:
            bad.append(raw)
        elif vowels == 0 and len(w) >= 6:
            bad.append(raw)
        elif _max_consonant_run(w) >= max_consonant_run + 2 and ratio < min_vowel_ratio:
            bad.append(raw)
    return bad


def normalize_for_repeat(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


# =====================================================================
#  STORAGE (SQLite)
# =====================================================================

class Store:
    def __init__(self, path: str):
        self.db = sqlite3.connect(path)
        self.db.execute("""CREATE TABLE IF NOT EXISTS strikes(
            id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER, user_id INTEGER,
            rule TEXT, reason TEXT, created REAL)""")
        self.db.execute("""CREATE TABLE IF NOT EXISTS age_verified(
            guild_id INTEGER, user_id INTEGER, verified_at REAL, PRIMARY KEY(guild_id, user_id))""")
        self.db.execute("""CREATE TABLE IF NOT EXISTS age_pending(
            guild_id INTEGER, user_id INTEGER, channel_id INTEGER, deadline REAL,
            PRIMARY KEY(guild_id, user_id))""")
        self.db.commit()

    def add_strike(self, guild_id: int, user_id: int, rule: str, reason: str) -> None:
        self.db.execute("INSERT INTO strikes(guild_id,user_id,rule,reason,created) VALUES(?,?,?,?,?)",
                        (guild_id, user_id, rule, reason, time.time()))
        self.db.commit()

    def active_strikes(self, guild_id: int, user_id: int, decay_days: float) -> list[tuple]:
        cutoff = time.time() - decay_days * 86400
        return self.db.execute(
            "SELECT id, rule, reason, created FROM strikes WHERE guild_id=? AND user_id=? AND created>=? ORDER BY created",
            (guild_id, user_id, cutoff)).fetchall()

    def clear_strikes(self, guild_id: int, user_id: int) -> int:
        cur = self.db.execute("DELETE FROM strikes WHERE guild_id=? AND user_id=?", (guild_id, user_id))
        self.db.commit()
        return cur.rowcount

    def remove_last_strike(self, guild_id: int, user_id: int) -> None:
        self.db.execute("""DELETE FROM strikes WHERE id=(SELECT id FROM strikes WHERE guild_id=? AND user_id=?
                           ORDER BY created DESC LIMIT 1)""", (guild_id, user_id))
        self.db.commit()

    def is_age_verified(self, guild_id: int, user_id: int) -> bool:
        return self.db.execute("SELECT 1 FROM age_verified WHERE guild_id=? AND user_id=?",
                               (guild_id, user_id)).fetchone() is not None

    def set_age_verified(self, guild_id: int, user_id: int) -> None:
        self.db.execute("INSERT OR REPLACE INTO age_verified VALUES(?,?,?)", (guild_id, user_id, time.time()))
        self.db.execute("DELETE FROM age_pending WHERE guild_id=? AND user_id=?", (guild_id, user_id))
        self.db.commit()

    def add_pending(self, guild_id: int, user_id: int, channel_id: int, deadline: float) -> None:
        self.db.execute("INSERT OR REPLACE INTO age_pending VALUES(?,?,?,?)", (guild_id, user_id, channel_id, deadline))
        self.db.commit()

    def remove_pending(self, guild_id: int, user_id: int) -> None:
        self.db.execute("DELETE FROM age_pending WHERE guild_id=? AND user_id=?", (guild_id, user_id))
        self.db.commit()

    def all_pending(self) -> list[tuple]:
        return self.db.execute("SELECT guild_id, user_id, channel_id, deadline FROM age_pending").fetchall()

    def pending_for_user(self, user_id: int) -> list[tuple]:
        return self.db.execute("SELECT guild_id, user_id, channel_id, deadline FROM age_pending WHERE user_id=?",
                               (user_id,)).fetchall()


# =====================================================================
#  RULES TEXT
# =====================================================================

RULES_TEXT = """**Welcome to the paradise!** Please follow the rules below to keep the server clean, friendly, and enjoyable for everyone.

**1. DISCORD & AGE GUIDELINES**
• **Follow Discord ToS** — All members must strictly adhere to the Discord Terms of Service and Community Guidelines.
• **Age Requirement** — You must meet Discord's minimum age requirement (13+) to participate in this server.

**2. COMMUNITY & RESPECT**
• **Be Respectful** — Treat every member with basic respect and courtesy. Harassment, hate speech, bullying, and bigotry will result in an immediate ban.
• **Keep Drama Out** — Leave personal fights, toxicity, and arguments outside the server or take them to private messages.

**3. CHAT & CONTENT RULES**
• **No Brain Rot** — Keep the chat free of continuous brain rot spam, unreadable gibberish, and repetitive meme phrases.
• **No Spamming** — Avoid wall-of-text spam, capital letter abuse, emoji flooding, or repeating the same message multiple times.
• **Keep Channels On-Topic** — Post content, media, and discussions in the correct channels.

**4. PINGS & PRIVACY**
• **Do Not Ping Owner or Staff** — Respect the staff's time. Do not tag/ping the owner or moderators directly.
• **No Direct Messaging (DMs)** — Do not DM staff members with questions or issues; use the proper help or ticket channels.
• **No Mass Pinging** — Do not randomly ping other members or abuse any pingable roles.

**5. PROMOTION & LINK POLICY**
• **No Self-Promotion** — Do not advertise your personal social media, YouTube, streams, or other Discord servers in public chats.
• **No DM Advertising** — Mass messaging members with invite links or self-promotions is strictly forbidden.

**6. STAFF AUTHORITY**
⚠️ **Staff Disclaimer:** Moderators and admins have the final say. Breaking rules may result in warnings, temporary mutes, kicks, or permanent bans depending on the severity.

Please don't ping <@{protected}> at all — you will get warned or it could lead to a timeout and ban."""


def ladder_step(strike_number: int) -> tuple[str, int]:
    ladder = config.STRIKE_LADDER or [("warn", 0)]
    idx = min(max(strike_number, 1), len(ladder)) - 1
    return ladder[idx]


def describe_step(step: tuple[str, int]) -> str:
    action, minutes = step
    if action == "ban":
        return "a ban"
    if action == "timeout":
        if minutes % 1440 == 0 and minutes >= 1440:
            return f"a {minutes // 1440}-day timeout"
        if minutes % 60 == 0 and minutes >= 60:
            h = minutes // 60
            return f"a {h}-hour timeout"
        return f"a {minutes}-minute timeout"
    return "a warning"


# =====================================================================
#  BOT
# =====================================================================

@dataclass
class Violation:
    rule: str
    reason: str
    instant_ban: bool = False


class CyanBot(discord.Client):
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True
        intents.members = True
        super().__init__(intents=intents)
        self.tree = app_commands.CommandTree(self)
        self.store = Store(DB_PATH)
        self.recent: dict[tuple[int, int], deque] = defaultdict(lambda: deque(maxlen=50))
        self.age_tasks: dict[tuple[int, int], asyncio.Task] = {}
        self.synced = False

    async def setup_hook(self):
        register_commands(self)
        try:
            if config.GUILD_ID:
                g = discord.Object(id=int(config.GUILD_ID))
                self.tree.copy_global_to(guild=g)
                await self.tree.sync(guild=g)
            else:
                await self.tree.sync()
            self.synced = True
        except Exception:
            log.exception("Could not sync slash commands")
        for gid, uid, cid, deadline in self.store.all_pending():
            self.schedule_age_timeout(gid, uid, cid, deadline)
        self.cleanup_loop.start()

    async def on_ready(self):
        log.info("Logged in as %s (id %s). In %d server(s).", self.user, getattr(self.user, "id", "?"), len(self.guilds))

    @tasks.loop(hours=6)
    async def cleanup_loop(self):
        try:
            cutoff = time.time() - max(config.STRIKE_DECAY_DAYS, 1) * 86400 * 2
            self.store.db.execute("DELETE FROM strikes WHERE created < ?", (cutoff,))
            self.store.db.commit()
        except Exception:
            log.exception("cleanup failed")

    # ---------------- helpers ----------------

    def is_exempt(self, member: discord.Member) -> bool:
        if member.guild and member.id == member.guild.owner_id:
            return True
        if member.bot:
            return True
        role_ids = {r.id for r in getattr(member, "roles", [])}
        if role_ids & set(config.EXEMPT_ROLE_IDS):
            return True
        if config.EXEMPT_ADMINISTRATORS and getattr(member.guild_permissions, "administrator", False):
            return True
        return False

    def is_staff_member(self, member) -> bool:
        if not isinstance(member, discord.Member):
            return False
        if member.id == member.guild.owner_id or member.id in config.PROTECTED_USER_IDS:
            return True
        return bool({r.id for r in member.roles} & set(config.STAFF_ROLE_IDS))

    async def log_action(self, guild: discord.Guild, title: str, member=None, *, color=discord.Color.orange(),
                         fields: Optional[dict] = None, content: Optional[str] = None):
        if not config.LOG_CHANNEL_ID:
            return
        channel = guild.get_channel(int(config.LOG_CHANNEL_ID))
        if channel is None:
            try:
                channel = await guild.fetch_channel(int(config.LOG_CHANNEL_ID))
            except Exception:
                log.warning("Log channel %s not found", config.LOG_CHANNEL_ID)
                return
        embed = discord.Embed(title=title, color=color, timestamp=dt.datetime.now(dt.timezone.utc))
        if member is not None:
            embed.add_field(name="Member", value=f"{member} ({member.id})", inline=False)
        for k, v in (fields or {}).items():
            embed.add_field(name=k, value=str(v)[:1024] or "-", inline=False)
        if content:
            embed.add_field(name="Message", value=content[:1000], inline=False)
        embed.set_footer(text=config.BOT_NAME)
        try:
            await channel.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())
        except Exception:
            log.exception("Could not write to log channel")

    async def safe_dm(self, user, text: str) -> bool:
        if not config.SEND_DM_ON_PUNISHMENT:
            return False
        try:
            await user.send(text)
            return True
        except Exception:
            return False  # DMs closed - that's fine

    async def public_notice(self, channel, text: str):
        try:
            await channel.send(text, delete_after=config.NOTICE_DELETE_SECONDS,
                               allowed_mentions=discord.AllowedMentions.none())
        except Exception:
            pass

    async def delete_message(self, message: discord.Message) -> bool:
        try:
            await message.delete()
            return True
        except discord.NotFound:
            return True
        except Exception:
            return False

    # ---------------- punishment ladder ----------------

    async def apply_strike(self, member: discord.Member, rule: str, reason: str, *,
                           message: Optional[discord.Message] = None, channel=None,
                           moderator: Optional[str] = None) -> str:
        """Add a strike and apply the ladder step. Returns a short description of what happened."""
        guild = member.guild
        channel = channel or (message.channel if message else None)
        if message is not None:
            await self.delete_message(message)

        self.store.add_strike(guild.id, member.id, rule, reason)
        count = len(self.store.active_strikes(guild.id, member.id, config.STRIKE_DECAY_DAYS))
        step = ladder_step(count)
        action, minutes = step
        total = len(config.STRIKE_LADDER)
        result = ""
        problem = ""

        if action == "ban":
            try:
                await guild.ban(member, reason=f"{config.BOT_NAME}: strike {count} - {rule}", delete_message_seconds=0)
                result = "banned"
            except discord.Forbidden:
                problem = "I don't have permission to ban this member (check Ban Members and my role position)."
            except Exception as e:
                problem = f"Ban failed: {e}"
        elif action == "timeout":
            try:
                await member.timeout(dt.timedelta(minutes=minutes), reason=f"{config.BOT_NAME}: strike {count} - {rule}")
                result = f"timed out for {describe_step(step).replace('a ', '', 1)}"
            except discord.Forbidden:
                problem = "I don't have permission to time out this member (check Moderate Members and my role position)."
            except Exception as e:
                problem = f"Timeout failed: {e}"
        else:
            result = "warned"

        if problem:
            result = (result + " " if result else "") + f"(FAILED: {problem})"

        # message to the member
        if action == "ban":
            outcome = "You have been banned from the server."
        elif action == "timeout":
            outcome = f"You have been timed out for {describe_step(step).replace('a ', '', 1).replace(' timeout', '')}."
        else:
            outcome = "This is a warning."
        nxt = ""
        if action != "ban":
            nxt = f" Next time: {describe_step(ladder_step(count + 1))}."

        if channel is not None and action != "ban":
            await self.public_notice(channel, f"⚠️ {member.mention} — {reason}. Strike {count}/{total}. {outcome}{nxt}")
        elif channel is not None:
            await self.public_notice(channel, f"⛔ {member.mention} was banned (strike {count}/{total}: {reason}).")

        await self.safe_dm(member, (
            f"**{guild.name} — moderation notice**\n"
            f"Rule broken: **{rule}**\n"
            f"Details: {reason}\n"
            f"Strike {count} of {total}. {outcome}{nxt}\n"
            f"Please read the server rules. Strikes expire after {config.STRIKE_DECAY_DAYS} days."))

        await self.log_action(guild, f"Strike {count}/{total} — {result or action}", member,
                              color=discord.Color.red() if action == "ban" else discord.Color.orange(),
                              fields={"Rule": rule, "Reason": reason, "Action": result or action,
                                      "Channel": getattr(channel, "mention", "-"),
                                      **({"By": moderator} if moderator else {})},
                              content=message.content if message else None)
        return f"strike {count}: {result or action}"

    async def instant_ban(self, member: discord.Member, rule: str, reason: str, *,
                          message: Optional[discord.Message] = None, channel=None):
        guild = member.guild
        channel = channel or (message.channel if message else None)
        if message is not None:
            await self.delete_message(message)
        result = "banned"
        try:
            await guild.ban(member, reason=f"{config.BOT_NAME}: {rule} - {reason}", delete_message_seconds=0)
        except discord.Forbidden:
            result = "BAN FAILED (missing Ban Members permission or my role is too low)"
        except Exception as e:
            result = f"BAN FAILED ({e})"
        if channel is not None:
            await self.public_notice(channel, f"⛔ {member.mention} was banned: {rule}.")
        await self.safe_dm(member, f"**{guild.name}**\nYou were banned.\nRule: {rule}\nDetails: {reason}")
        await self.log_action(guild, f"Instant ban — {result}", member, color=discord.Color.dark_red(),
                              fields={"Rule": rule, "Reason": reason, "Channel": getattr(channel, "mention", "-")},
                              content=message.content if message else None)

    # ---------------- detection ----------------

    def detect(self, message: discord.Message) -> list[Violation]:
        v: list[Violation] = []
        text = message.content or ""
        author = message.author
        guild = message.guild

        # Hate speech / slurs / severe harassment (ladder by default; instant ban if enabled)
        hits = find_phrases(text, config.INSTANT_BAN_WORDS) + find_phrases(text, config.INSTANT_BAN_PHRASES)
        if hits:
            v.append(Violation("Harassment / hate speech / bigotry (Rule 2)",
                               "Hate speech, slurs or severe harassment",
                               instant_ban=getattr(config, "HATE_SPEECH_INSTANT_BAN", False)))

        # Who is being pinged?
        staff_pinged = []
        protected_pinged = []
        mentioned_users = list(message.mentions)
        if config.COUNT_REPLY_PINGS and message.reference is not None:
            ref = message.reference.resolved
            if hasattr(ref, "author") and ref.author in mentioned_users:
                pass  # already in mentions
        for u in mentioned_users:
            if u.id == author.id:
                continue
            if u.id in config.PROTECTED_USER_IDS:
                protected_pinged.append(u)
            elif self.is_staff_member(u):
                staff_pinged.append(u)
        staff_roles_pinged = [r for r in message.role_mentions if r.id in config.STAFF_ROLE_IDS]
        # raw check for the protected IDs (covers replies where the user object isn't cached)
        for pid in config.PROTECTED_USER_IDS:
            if (f"<@{pid}>" in text or f"<@!{pid}>" in text) and all(u.id != pid for u in protected_pinged):
                protected_pinged.append(discord.Object(id=pid))

        targets_staff = bool(staff_pinged or protected_pinged or staff_roles_pinged)
        if not targets_staff and message.reference is not None:
            ref = message.reference.resolved
            if hasattr(ref, "author") and ref.author.id != author.id and self.is_staff_member(ref.author):
                targets_staff = True

        if protected_pinged:
            v.append(Violation("Do not ping the owner (Rule 4)", "Pinging the owner is not allowed"))
        elif staff_pinged or staff_roles_pinged:
            v.append(Violation("Do not ping staff (Rule 4)", "Pinging moderators/staff is not allowed"))

        # Mass ping
        user_mention_count = len({u.id for u in message.mentions if u.id != author.id})
        if user_mention_count > config.MAX_USER_MENTIONS:
            v.append(Violation("No mass pinging (Rule 4)", f"Pinging {user_mention_count} members at once"))
        if config.BLOCK_EVERYONE_PINGS and message.mention_everyone:
            v.append(Violation("No mass pinging (Rule 4)", "Using @everyone / @here"))
        other_role_pings = [r for r in message.role_mentions if r.id not in config.STAFF_ROLE_IDS]
        if config.BLOCK_ROLE_PINGS and other_role_pings:
            v.append(Violation("No mass pinging (Rule 4)", "Pinging a role"))

        # Cussing / disrespect toward staff
        if config.PROFANITY_ENABLED:
            swears = find_phrases(text, config.PROFANITY_WORDS)
            if swears:
                if targets_staff:
                    v.append(Violation("Disrespect toward staff (Rule 2)", "Cussing at a staff member"))
                else:
                    v.append(Violation("No cussing (Rule 2)", "Cussing / profanity"))
            elif targets_staff and find_phrases(text, config.DISRESPECT_WORDS):
                v.append(Violation("Disrespect toward staff (Rule 2)", "Being disrespectful to a staff member"))

        # Drama / insults
        if find_phrases(text, config.TOXIC_PHRASES) and not any("staff" in x.rule.lower() for x in v):
            v.append(Violation("Keep drama out (Rule 2)", "Toxicity / insults"))

        # Brain rot
        if find_phrases(text, config.BRAIN_ROT_PHRASES):
            v.append(Violation("No brain rot (Rule 3)", "Brain rot / repetitive meme phrases"))
        if config.GIBBERISH_ENABLED:
            bad = gibberish_words(text, config.GIBBERISH_MIN_WORD_LENGTH, config.GIBBERISH_MIN_VOWEL_RATIO,
                                  config.GIBBERISH_MAX_CONSONANT_RUN)
            if len(bad) >= config.GIBBERISH_MIN_BAD_WORDS:
                v.append(Violation("No brain rot (Rule 3)", "Unreadable gibberish"))

        # Spam
        if is_wall_of_text(text, config.MAX_MESSAGE_LENGTH, config.MAX_LINES):
            v.append(Violation("No spamming (Rule 3)", "Wall-of-text spam"))
        if is_caps_abuse(text, config.CAPS_MIN_LENGTH, config.CAPS_MAX_PERCENT):
            v.append(Violation("No spamming (Rule 3)", "Capital letter abuse"))
        if count_emojis(text) > config.MAX_EMOJIS:
            v.append(Violation("No spamming (Rule 3)", "Emoji flooding"))

        key = (guild.id, author.id)
        now = time.time()
        hist = self.recent[key]
        norm = normalize_for_repeat(text)
        has_attach = bool(message.attachments) or bool(message.stickers)
        hist.append((now, norm, has_attach))
        same = [h for h in hist if now - h[0] <= config.REPEAT_WINDOW_SECONDS and h[1] == norm and (norm or h[2])]
        if norm and len(same) >= config.REPEAT_COUNT:
            v.append(Violation("No spamming (Rule 3)", "Repeating the same message"))
            hist.clear()
        burst = [h for h in hist if now - h[0] <= config.FLOOD_WINDOW_SECONDS]
        if len(burst) >= config.FLOOD_COUNT:
            v.append(Violation("No spamming (Rule 3)", "Sending messages too fast"))
            hist.clear()

        # Self promotion
        chan_id = message.channel.id
        parent_id = getattr(message.channel, "parent_id", None)
        promo_ok = chan_id in config.PROMO_ALLOWED_CHANNEL_IDS or (parent_id in config.PROMO_ALLOWED_CHANNEL_IDS)
        if config.BLOCK_DISCORD_INVITES and has_invite(text) and not promo_ok:
            v.append(Violation("No self-promotion (Rule 5)", "Posting a Discord invite link"))
        elif find_promo_links(text, config.PROMO_DOMAINS) and not promo_ok:
            v.append(Violation("No self-promotion (Rule 5)", "Posting social media / stream links"))

        # On-topic channel rules
        rules = config.CHANNEL_RULES.get(chan_id) or (config.CHANNEL_RULES.get(parent_id) if parent_id else None)
        if rules:
            link = has_link(text)
            media = has_attach or bool(message.embeds and any(e.type in ("image", "video", "gifv") for e in message.embeds))
            if rules.get("media_only") and not (media or link):
                v.append(Violation("Keep channels on-topic (Rule 3)", "This channel is for media/links only"))
            elif rules.get("links_only") and not link:
                v.append(Violation("Keep channels on-topic (Rule 3)", "This channel is for links only"))
            if rules.get("text_only") and (link or media):
                v.append(Violation("Keep channels on-topic (Rule 3)", "No links or media in this channel"))
            if rules.get("allow_links") is False and link and not rules.get("text_only"):
                v.append(Violation("Keep channels on-topic (Rule 3)", "Links are not allowed in this channel"))
            if rules.get("allow_media") is False and media and not rules.get("text_only"):
                v.append(Violation("Keep channels on-topic (Rule 3)", "Media is not allowed in this channel"))
        return v

    # ---------------- age check ----------------

    def looks_young(self, text: str) -> bool:
        t = re.sub(r"\s+", " ", (text or "").lower().replace("’", "'"))
        for p in config.YOUNG_MEMBER_PHRASES:
            p2 = re.sub(r"\s+", " ", p.lower().replace("’", "'"))
            if re.search(r"(?<![a-z0-9])" + re.escape(p2) + r"(?![a-z0-9])", t):
                return True
        # "im 12 years old", "i am 11 yo"
        m = re.search(r"\b(?:i'?m|i am|im)\s+(\d{1,2})\s*(?:years?\s*old|yrs?\s*old|yo|y/o)\b", t)
        if m and int(m.group(1)) < config.MINIMUM_AGE:
            return True
        return False

    async def start_age_check(self, member: discord.Member, channel, trigger: str):
        guild = member.guild
        key = (guild.id, member.id)
        if key in self.age_tasks or self.store.is_age_verified(guild.id, member.id):
            return
        deadline = time.time() + config.AGE_CHECK_WAIT_MINUTES * 60
        self.store.add_pending(guild.id, member.id, getattr(channel, "id", 0) or 0, deadline)
        ask = (f"{member.mention} Quick age check for the server rules (13+ required): "
               f"please reply with your age as a number within {config.AGE_CHECK_WAIT_MINUTES} minutes.")
        asked_in = "channel"
        if config.AGE_CHECK_ASK_IN == "dm":
            try:
                await member.send(f"Quick age check for **{guild.name}** (13+ required): please reply here with "
                                  f"your age as a number within {config.AGE_CHECK_WAIT_MINUTES} minutes.")
                asked_in = "dm"
            except Exception:
                asked_in = "channel"
        if asked_in == "channel" and channel is not None:
            try:
                await channel.send(ask, allowed_mentions=discord.AllowedMentions(users=[member], everyone=False, roles=False))
            except Exception:
                pass
        self.schedule_age_timeout(guild.id, member.id, getattr(channel, "id", 0) or 0, deadline)
        await self.log_action(guild, "Age check started", member, color=discord.Color.gold(),
                              fields={"Trigger": trigger, "Asked in": asked_in,
                                      "Wait": f"{config.AGE_CHECK_WAIT_MINUTES} minutes"})

    def schedule_age_timeout(self, gid: int, uid: int, cid: int, deadline: float):
        key = (gid, uid)
        if key in self.age_tasks:
            return
        self.age_tasks[key] = asyncio.create_task(self._age_timeout(gid, uid, cid, deadline))

    async def _age_timeout(self, gid: int, uid: int, cid: int, deadline: float):
        try:
            await asyncio.sleep(max(0.0, deadline - time.time()))
            still = [p for p in self.store.pending_for_user(uid) if p[0] == gid]
            self.age_tasks.pop((gid, uid), None)
            if not still:
                return
            guild = self.get_guild(gid)
            if guild is None:
                return
            self.store.remove_pending(gid, uid)
            member = guild.get_member(uid)
            if member is None:
                try:
                    member = await guild.fetch_member(uid)
                except Exception:
                    return
            if self.is_exempt(member):
                return
            channel = guild.get_channel(cid) if cid else None
            await self.apply_strike(member, "Age check (Rule 1)",
                                    f"Did not answer the age check within {config.AGE_CHECK_WAIT_MINUTES} minutes",
                                    channel=channel)
        except asyncio.CancelledError:
            pass
        except Exception:
            log.exception("age timeout failed")
        finally:
            self.age_tasks.pop((gid, uid), None)

    async def handle_age_answer(self, message: discord.Message, pending_guild_id: int) -> bool:
        """Returns True if the message was an age answer and was handled."""
        guild = self.get_guild(pending_guild_id)
        if guild is None:
            return False
        m = re.search(r"\b(\d{1,3})\b", message.content or "")
        if not m:
            return False
        age = int(m.group(1))
        if age > 120:
            return False
        uid = message.author.id
        self.store.remove_pending(guild.id, uid)
        t = self.age_tasks.pop((guild.id, uid), None)
        if t:
            t.cancel()
        member = guild.get_member(uid)
        if member is None:
            try:
                member = await guild.fetch_member(uid)
            except Exception:
                return True
        if message.guild is None:
            try:
                await message.author.send("Thanks! Your answer was recorded.")
            except Exception:
                pass
        if age < config.MINIMUM_AGE:
            action = config.UNDERAGE_ACTION
            result = f"flagged only (action = {action})"
            if action == "ban":
                try:
                    await guild.ban(member, reason=f"{config.BOT_NAME}: under {config.MINIMUM_AGE} (said age {age})")
                    result = "banned"
                except Exception as e:
                    result = f"BAN FAILED ({e})"
            elif action == "kick":
                try:
                    await member.kick(reason=f"{config.BOT_NAME}: under {config.MINIMUM_AGE} (said age {age})")
                    result = "kicked"
                except Exception as e:
                    result = f"KICK FAILED ({e})"
            if message.guild is not None:
                await self.delete_message(message)
            await self.log_action(guild, f"🚨 Underage member — {result}", member, color=discord.Color.dark_red(),
                                  fields={"Said age": age, "Action": result}, content=message.content)
        else:
            self.store.set_age_verified(guild.id, uid)
            if message.guild is not None:
                await self.public_notice(message.channel, f"✅ Thanks {member.mention}, you're verified.")
            await self.log_action(guild, "Age check passed", member, color=discord.Color.green(),
                                  fields={"Said age": age})
        return True

    # ---------------- events ----------------

    async def on_message(self, message: discord.Message):
        try:
            await self._on_message(message)
        except Exception:
            log.exception("Error while handling a message (ignored, bot keeps running)")

    async def _on_message(self, message: discord.Message):
        if message.author.bot or message.webhook_id:
            return

        # DM: maybe an answer to an age check
        if message.guild is None:
            for p in self.store.pending_for_user(message.author.id):
                if await self.handle_age_answer(message, p[0]):
                    return
            return

        author = message.author
        if not isinstance(author, discord.Member):
            return

        # Pending age check answer in the server
        pend = [p for p in self.store.pending_for_user(author.id) if p[0] == message.guild.id]
        if pend and not self.is_exempt(author):
            if await self.handle_age_answer(message, message.guild.id):
                return

        if self.is_exempt(author):
            return
        if message.type not in (discord.MessageType.default, discord.MessageType.reply):
            return

        violations = self.detect(message)
        if violations:
            instant = [x for x in violations if x.instant_ban]
            if instant:
                await self.instant_ban(author, instant[0].rule, instant[0].reason, message=message)
                return
            # several rules broken in one message = one strike; list them all
            rules = "; ".join(dict.fromkeys(x.rule for x in violations))
            reasons = "; ".join(dict.fromkeys(x.reason for x in violations))
            await self.apply_strike(author, rules, reasons, message=message)
            return

        if (config.AGE_CHECK_ENABLED and not self.store.is_age_verified(message.guild.id, author.id)
                and self.looks_young(message.content)):
            await self.start_age_check(author, message.channel, "Message looked like it came from someone under 13")

    async def on_message_edit(self, before: discord.Message, after: discord.Message):
        # Catch people who edit a clean message into a rule-breaking one.
        try:
            if before.content != after.content:
                await self._on_message(after)
        except Exception:
            log.exception("Error while handling an edit")


# =====================================================================
#  SLASH COMMANDS
# =====================================================================

def is_staff_command_user(interaction: discord.Interaction) -> bool:
    m = interaction.user
    if interaction.guild is None or not isinstance(m, discord.Member):
        return False
    if m.id == interaction.guild.owner_id:
        return True
    perms = m.guild_permissions
    if perms.administrator or perms.manage_guild or perms.moderate_members or perms.ban_members:
        return True
    ids = {r.id for r in m.roles}
    return bool(ids & (set(config.STAFF_ROLE_IDS) | set(config.EXEMPT_ROLE_IDS)))


def staff_only():
    async def predicate(interaction: discord.Interaction) -> bool:
        if is_staff_command_user(interaction):
            return True
        raise app_commands.CheckFailure("Only the owner and staff can use this command.")
    return app_commands.check(predicate)


def register_commands(bot: CyanBot):
    tree = bot.tree

    @tree.error
    async def on_app_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
        msg = str(error) if isinstance(error, app_commands.CheckFailure) else "Something went wrong with that command."
        if not isinstance(error, app_commands.CheckFailure):
            log.error("Slash command error: %r", error)
        try:
            if interaction.response.is_done():
                await interaction.followup.send(msg, ephemeral=True)
            else:
                await interaction.response.send_message(msg, ephemeral=True)
        except Exception:
            pass

    def guard_target(interaction: discord.Interaction, member: discord.Member) -> Optional[str]:
        if member.id == interaction.guild.owner_id:
            return "You can't do that to the server owner."
        if member.bot:
            return "You can't do that to a bot."
        return None

    @tree.command(name="rules", description="Post the Cyan server rules")
    @staff_only()
    async def rules(interaction: discord.Interaction):
        protected = config.PROTECTED_USER_IDS[0] if config.PROTECTED_USER_IDS else interaction.guild.owner_id
        embed = discord.Embed(title="Cyan Server Rules", description=RULES_TEXT.format(protected=protected),
                              color=discord.Color.teal())
        await interaction.channel.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())
        await interaction.response.send_message("Rules posted.", ephemeral=True)

    @tree.command(name="warn", description="Give a member a strike (uses the normal ladder)")
    @app_commands.describe(member="Who to warn", reason="Why")
    @staff_only()
    async def warn(interaction: discord.Interaction, member: discord.Member, reason: str = "Rule violation"):
        err = guard_target(interaction, member)
        if err:
            return await interaction.response.send_message(err, ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        res = await bot.apply_strike(member, "Staff warning", reason, channel=interaction.channel,
                                     moderator=str(interaction.user))
        await interaction.followup.send(f"{member.mention}: {res}", ephemeral=True)

    @tree.command(name="strikes", description="See a member's active strikes")
    @staff_only()
    async def strikes(interaction: discord.Interaction, member: discord.Member):
        rows = bot.store.active_strikes(interaction.guild.id, member.id, config.STRIKE_DECAY_DAYS)
        if not rows:
            return await interaction.response.send_message(f"{member.mention} has no active strikes.", ephemeral=True)
        lines = [f"{i}. {r[1]} — {r[2]} (<t:{int(r[3])}:R>)" for i, r in enumerate(rows, 1)]
        await interaction.response.send_message(
            f"**{member}** has {len(rows)} active strike(s):\n" + "\n".join(lines)[:1800], ephemeral=True)

    @tree.command(name="clearstrikes", description="Clear all strikes for a member")
    @staff_only()
    async def clearstrikes(interaction: discord.Interaction, member: discord.Member):
        n = bot.store.clear_strikes(interaction.guild.id, member.id)
        await bot.log_action(interaction.guild, "Strikes cleared", member, color=discord.Color.blue(),
                             fields={"Cleared": n, "By": str(interaction.user)})
        await interaction.response.send_message(f"Cleared {n} strike(s) for {member.mention}.", ephemeral=True)

    @tree.command(name="timeout", description="Time out a member")
    @app_commands.describe(minutes="How many minutes (max 40320 = 28 days)")
    @staff_only()
    async def timeout_cmd(interaction: discord.Interaction, member: discord.Member,
                          minutes: app_commands.Range[int, 1, 40320], reason: str = "No reason given"):
        err = guard_target(interaction, member)
        if err:
            return await interaction.response.send_message(err, ephemeral=True)
        try:
            await member.timeout(dt.timedelta(minutes=minutes), reason=f"{interaction.user}: {reason}")
        except discord.Forbidden:
            return await interaction.response.send_message(
                "I couldn't time them out. Check my Moderate Members permission and that my role is above theirs.",
                ephemeral=True)
        await bot.log_action(interaction.guild, "Timeout (staff)", member, fields={
            "Minutes": minutes, "Reason": reason, "By": str(interaction.user)})
        await interaction.response.send_message(f"Timed out {member.mention} for {minutes} minute(s).", ephemeral=True)

    @tree.command(name="untimeout", description="Remove a member's timeout")
    @staff_only()
    async def untimeout(interaction: discord.Interaction, member: discord.Member):
        try:
            await member.timeout(None, reason=f"Timeout removed by {interaction.user}")
        except discord.Forbidden:
            return await interaction.response.send_message("I couldn't remove that timeout (permissions / role order).",
                                                           ephemeral=True)
        await bot.log_action(interaction.guild, "Timeout removed (staff)", member, fields={"By": str(interaction.user)})
        await interaction.response.send_message(f"Removed timeout for {member.mention}.", ephemeral=True)

    @tree.command(name="kick", description="Kick a member")
    @staff_only()
    async def kick(interaction: discord.Interaction, member: discord.Member, reason: str = "No reason given"):
        err = guard_target(interaction, member)
        if err:
            return await interaction.response.send_message(err, ephemeral=True)
        try:
            await member.kick(reason=f"{interaction.user}: {reason}")
        except discord.Forbidden:
            return await interaction.response.send_message(
                "I couldn't kick them. Check my Kick Members permission and that my role is above theirs.", ephemeral=True)
        await bot.log_action(interaction.guild, "Kick (staff)", member, fields={"Reason": reason, "By": str(interaction.user)})
        await interaction.response.send_message(f"Kicked {member}.", ephemeral=True)

    @tree.command(name="ban", description="Ban a member")
    @staff_only()
    async def ban(interaction: discord.Interaction, member: discord.Member, reason: str = "No reason given"):
        err = guard_target(interaction, member)
        if err:
            return await interaction.response.send_message(err, ephemeral=True)
        try:
            await interaction.guild.ban(member, reason=f"{interaction.user}: {reason}")
        except discord.Forbidden:
            return await interaction.response.send_message(
                "I couldn't ban them. Check my Ban Members permission and that my role is above theirs.", ephemeral=True)
        await bot.log_action(interaction.guild, "Ban (staff)", member, color=discord.Color.red(),
                             fields={"Reason": reason, "By": str(interaction.user)})
        await interaction.response.send_message(f"Banned {member}.", ephemeral=True)

    @tree.command(name="underage", description="Ban a member for being under 13")
    @staff_only()
    async def underage(interaction: discord.Interaction, member: discord.Member, evidence: str = ""):
        err = guard_target(interaction, member)
        if err:
            return await interaction.response.send_message(err, ephemeral=True)
        try:
            await interaction.guild.ban(member, reason=f"{interaction.user}: underage (under 13). {evidence}".strip())
        except discord.Forbidden:
            return await interaction.response.send_message("I couldn't ban them (permissions / role order).", ephemeral=True)
        await bot.log_action(interaction.guild, "Underage ban (staff)", member, color=discord.Color.red(),
                             fields={"Evidence": evidence or "-", "By": str(interaction.user)})
        await interaction.response.send_message(f"Banned {member} for being underage.", ephemeral=True)

    @tree.command(name="unban", description="Unban a user by their ID")
    @staff_only()
    async def unban(interaction: discord.Interaction, user_id: str, reason: str = "No reason given"):
        try:
            uid = int(user_id.strip())
            user = await bot.fetch_user(uid)
            await interaction.guild.unban(user, reason=f"{interaction.user}: {reason}")
        except ValueError:
            return await interaction.response.send_message("That doesn't look like a user ID.", ephemeral=True)
        except discord.NotFound:
            return await interaction.response.send_message("That user isn't banned (or the ID is wrong).", ephemeral=True)
        except discord.Forbidden:
            return await interaction.response.send_message("I don't have permission to unban.", ephemeral=True)
        bot.store.clear_strikes(interaction.guild.id, uid)
        await bot.log_action(interaction.guild, "Unban (staff)", user, color=discord.Color.green(),
                             fields={"Reason": reason, "By": str(interaction.user)})
        await interaction.response.send_message(f"Unbanned {user} and cleared their strikes.", ephemeral=True)

    @tree.command(name="agecheck", description="Ask a member to confirm their age (13+ rule)")
    @staff_only()
    async def agecheck(interaction: discord.Interaction, member: discord.Member):
        err = guard_target(interaction, member)
        if err:
            return await interaction.response.send_message(err, ephemeral=True)
        if bot.is_exempt(member):
            return await interaction.response.send_message("That member is exempt from the rules.", ephemeral=True)
        await interaction.response.send_message(f"Started an age check for {member.mention}.", ephemeral=True)
        await bot.start_age_check(member, interaction.channel, f"Requested by {interaction.user} with /agecheck")

    @tree.command(name="report", description="Report a member to the staff log (e.g. DM ads, ToS problems)")
    @app_commands.describe(member="Who you're reporting", reason="What happened",
                           details="Optional: paste the message or describe the DM")
    async def report(interaction: discord.Interaction, member: discord.Member, reason: str, details: str = ""):
        if interaction.guild is None:
            return await interaction.response.send_message("Please use this inside the server.", ephemeral=True)
        await bot.log_action(interaction.guild, "🚩 Member report", member, color=discord.Color.purple(),
                             fields={"Reported by": f"{interaction.user} ({interaction.user.id})",
                                     "Reason": reason, "Details": details or "-",
                                     "Channel": getattr(interaction.channel, "mention", "-")})
        where = "the staff log" if config.LOG_CHANNEL_ID else "the bot (but no log channel is set yet)"
        await interaction.response.send_message(f"Thanks, your report was sent to {where}.", ephemeral=True)

    @tree.command(name="ticket", description="Find out where to get help (instead of DMing staff)")
    async def ticket(interaction: discord.Interaction):
        if config.HELP_CHANNEL_ID:
            txt = f"Please don't DM staff. Ask for help in <#{config.HELP_CHANNEL_ID}>."
        else:
            txt = "Please don't DM staff. Use the server's help or ticket channel instead."
        await interaction.response.send_message(txt, ephemeral=True)

    @tree.command(name="help", description="Find out where to get help (instead of DMing staff)")
    async def help_cmd(interaction: discord.Interaction):
        if config.HELP_CHANNEL_ID:
            txt = f"Please don't DM staff. Ask for help in <#{config.HELP_CHANNEL_ID}>."
        else:
            txt = "Please don't DM staff. Use the server's help or ticket channel instead."
        await interaction.response.send_message(txt, ephemeral=True)


def main():
    if not config.TOKEN:
        raise SystemExit("DISCORD_TOKEN is not set. Add a variable named DISCORD_TOKEN with your bot token.")
    bot = CyanBot()
    bot.run(config.TOKEN, log_handler=None)


if __name__ == "__main__":
    main()
