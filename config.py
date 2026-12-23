# ============================================================
#  CYAN SERVER - AUTO MODERATION BOT - SETTINGS
# ============================================================
# Everything you might want to change is in this one file.
# Change the values, save, and restart the bot.
#
# How to find an ID: in Discord go to
#   User Settings > Advanced > turn on Developer Mode.
# Then right-click a channel / role / user and click "Copy ID".
# IDs are long numbers. Keep them as numbers (no quotes).
# ------------------------------------------------------------

import os

# ---------- 1. BOT TOKEN ----------
# NEVER paste your token into this file. The bot reads it from a
# setting called DISCORD_TOKEN on your host (Railway > Variables).
TOKEN = os.environ.get("DISCORD_TOKEN", "")

# ---------- 2. YOUR SERVER ----------
# Optional. Your server's ID. If set, slash commands show up instantly.
# If left as 0, commands can take up to an hour to appear.
GUILD_ID = 0

# ---------- 3. LOG CHANNEL ----------
# The channel where the bot posts a log of everything it does.
# Make this a private staff-only channel. 0 = no logging.
LOG_CHANNEL_ID = 0

# ---------- 4. HELP / TICKET CHANNEL ----------
# Members who need help are pointed here instead of DMing staff.
# 0 = the bot will just say "use the help or ticket channel".
HELP_CHANNEL_ID = 0

# ---------- 5. EXEMPT ROLES (owner / admins) ----------
# Anyone with one of these roles skips ALL automatic rules.
# The server OWNER is ALWAYS exempt, even with an empty list.
# Example: EXEMPT_ROLE_IDS = [123456789012345678, 234567890123456789]
EXEMPT_ROLE_IDS = []

# Also skip automatic rules for members who have Discord's
# "Administrator" permission? (False = only owner + exempt roles skip.)
EXEMPT_ADMINISTRATORS = False

# ---------- 6. STAFF ----------
# Roles that count as "staff" (moderators/admins).
# Members who ping these roles, or people who have them, get punished.
STAFF_ROLE_IDS = []

# People who must NEVER be pinged (besides everyone with a staff role).
# 1387474956375425176 is already included, as requested in the rules.
PROTECTED_USER_IDS = [1387474956375425176]

# Also count replying to a staff member with the reply "ping" turned on?
COUNT_REPLY_PINGS = True

# ---------- 7. PUNISHMENT LADDER ----------
# Every rule break (including cussing and not answering an age check)
# adds ONE strike on this same ladder.
#   Strike 1 = warning (the bot tells them a timeout is next)
#   Strike 2 = 1 hour timeout
#   Strike 3 = ban
# Each step is ("warn", 0), ("timeout", minutes) or ("ban", 0).
# If someone gets more strikes than there are steps, the last step repeats.
STRIKE_LADDER = [
    ("warn", 0),
    ("timeout", 60),
    ("ban", 0),
]

# Strikes older than this many days stop counting.
STRIKE_DECAY_DAYS = 30

# How long (seconds) the short public "you broke a rule" notice stays
# before it deletes itself.
NOTICE_DELETE_SECONDS = 10

# Also send the person a private DM explaining which rule they broke?
SEND_DM_ON_PUNISHMENT = True

# Where the bot saves strikes (a small database file next to bot.py).
DATABASE_FILE = "cyan_modbot.db"

# ---------- 8. HATE SPEECH / HARASSMENT / SLURS ----------
# By default these follow the normal ladder (warning -> 1 hour timeout -> ban),
# just like every other rule. Set this to True to ban instantly instead.
HATE_SPEECH_INSTANT_BAN = False
#
# !!! FILL THIS IN !!!
# Put the slurs and hate-speech words the bot should catch below.
# (They are left out on purpose so this file stays clean.)
# Write them in lowercase, inside quotes, separated by commas.
# Example shape:  INSTANT_BAN_WORDS = ["word1", "word2"]
INSTANT_BAN_WORDS = [
    # "PUT_A_SLUR_HERE",
]

# Severe harassment phrases (these are fine to keep; edit as you like).
INSTANT_BAN_PHRASES = [
    "kill yourself",
    "kys",
    "go die",
    "neck yourself",
]

# ---------- 9. CUSSING / DISRESPECT ----------
# Cussing uses the SAME ladder as every other rule break.
PROFANITY_ENABLED = True
PROFANITY_WORDS = [
    "fuck", "fucking", "fucker", "motherfucker", "shit", "bullshit", "bitch",
    "asshole", "bastard", "dick", "piss", "crap", "damn", "goddamn", "cunt",
    "prick", "jackass", "dumbass", "douche", "douchebag", "twat", "wanker",
    "bollocks", "stfu", "gtfo",
]

# Disrespect aimed at staff: insults in a message that mentions or
# replies to a staff member (even without cussing), e.g. "@mod you are useless".
DISRESPECT_WORDS = [
    "useless", "stupid", "dumb", "idiot", "trash", "garbage", "pathetic",
    "loser", "clown", "suck", "sucks", "terrible", "horrible", "incompetent",
    "moron", "worthless", "bad mod", "bad mods", "worst mod", "worst mods",
    "shut up", "nobody asked", "cry about it", "l + ratio",
]

# ---------- 10. DRAMA / TOXICITY / INSULTS ----------
# "Keep drama out": insults and toxicity get a strike (warn, then escalate).
TOXIC_PHRASES = [
    "shut up", "nobody asked", "no one asked", "you're stupid", "youre stupid",
    "ur stupid", "you're dumb", "youre dumb", "ur dumb", "idiot", "moron",
    "loser", "you're trash", "youre trash", "ur trash", "pathetic",
    "get a life", "cry about it", "you're annoying", "youre annoying",
    "stfu", "ratio",
]

# ---------- 11. BRAIN ROT ----------
BRAIN_ROT_PHRASES = [
    "skibidi", "rizz", "rizzler", "gyatt", "fanum tax", "ohio", "sigma",
    "mewing", "mew", "grimace shake", "livvy dunne", "baby gronk",
    "sussy baka", "edge lord", "gooning", "goon", "delulu", "bussin",
    "no cap", "beta male", "looksmaxxing", "mogging", "aura points",
    "only in ohio", "hawk tuah", "skibidi toilet", "67", "6 7", "six seven",
]

# Gibberish (keyboard mash) detection.
GIBBERISH_ENABLED = True
GIBBERISH_MIN_WORD_LENGTH = 7      # only check words at least this long
GIBBERISH_MIN_VOWEL_RATIO = 0.18   # fewer vowels than this = suspicious
GIBBERISH_MAX_CONSONANT_RUN = 5    # 6+ consonants in a row = suspicious
GIBBERISH_MIN_BAD_WORDS = 1        # how many gibberish words trigger it

# ---------- 12. SPAM ----------
MAX_MESSAGE_LENGTH = 800          # wall of text: longer than this = strike
MAX_LINES = 15                    # or more lines than this

CAPS_MIN_LENGTH = 12              # only check caps on messages this long
CAPS_MAX_PERCENT = 70             # more than 70% capital letters = strike

MAX_EMOJIS = 8                    # more emojis than this = emoji flooding

REPEAT_COUNT = 3                  # same message this many times...
REPEAT_WINDOW_SECONDS = 30        # ...within this many seconds = strike

FLOOD_COUNT = 6                   # this many messages...
FLOOD_WINDOW_SECONDS = 7          # ...within this many seconds = flooding

# ---------- 13. KEEP CHANNELS ON TOPIC ----------
# Per-channel rules. Use the channel ID as the key.
#   "links_only": True   -> messages must contain a link
#   "media_only": True   -> messages must contain an image/video/file or link
#   "text_only":  True   -> no links and no attachments allowed
#   "allow_links": False -> no links allowed
#   "allow_media": False -> no attachments allowed
# Example:
# CHANNEL_RULES = {
#     111111111111111111: {"media_only": True},   # #media
#     222222222222222222: {"text_only": True},    # #general
# }
CHANNEL_RULES = {}

# ---------- 14. SELF-PROMOTION / LINKS ----------
BLOCK_DISCORD_INVITES = True

# Social media / streaming sites that count as self-promotion.
PROMO_DOMAINS = [
    "youtube.com", "youtu.be", "twitch.tv", "tiktok.com", "instagram.com",
    "twitter.com", "x.com", "facebook.com", "snapchat.com", "kick.com",
    "threads.net", "onlyfans.com", "linktr.ee",
]

# Channels where promo / social links ARE allowed (e.g. #self-promo).
PROMO_ALLOWED_CHANNEL_IDS = []

# ---------- 15. MASS PINGING ----------
MAX_USER_MENTIONS = 4   # pinging more than this many users at once = strike
BLOCK_EVERYONE_PINGS = True   # @everyone / @here by non-staff
BLOCK_ROLE_PINGS = True       # pinging roles by non-staff

# ---------- 16. AGE CHECK (must be 13+) ----------
AGE_CHECK_ENABLED = True

# Phrases that suggest a member might be under 13.
YOUNG_MEMBER_PHRASES = [
    "im 8", "im 9", "im 10", "im 11", "im 12",
    "i'm 8", "i'm 9", "i'm 10", "i'm 11", "i'm 12",
    "i am 8", "i am 9", "i am 10", "i am 11", "i am 12",
    "im eight", "im nine", "im ten", "im eleven", "im twelve",
    "in 3rd grade", "in 4th grade", "in 5th grade", "in 6th grade",
    "in third grade", "in fourth grade", "in fifth grade", "in sixth grade",
    "3rd grader", "4th grader", "5th grader", "6th grader",
    "my mom said", "my mum said", "my mommy said", "my mommy",
    "elementary school", "primary school",
]

# Where the bot asks for the age: "channel" (public) or "dm" (private).
AGE_CHECK_ASK_IN = "channel"

# Minutes the member has to answer.
AGE_CHECK_WAIT_MINUTES = 10

# Minimum age allowed.
MINIMUM_AGE = 13

# What to do if someone says they are under 13: "ban", "kick" or "flag".
# "flag" only posts to the log channel for staff to decide.
UNDERAGE_ACTION = "ban"

# ---------- 17. BOT LOOK ----------
BOT_NAME = "Cyan AutoMod"
