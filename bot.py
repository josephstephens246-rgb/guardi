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
