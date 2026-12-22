# Guardi setup

Guardi is the auto-moderation bot for the Cyan server. When you create the bot in the Discord Developer Portal, name it **Guardi** (you can change the name or picture there anytime).

# Cyan AutoMod — Setup Guide (no coding needed)

This bot watches your server and enforces your rules by itself. You can do every step below from your Android phone.

**What you need:** a free GitHub account and a free Railway account, plus about 20 minutes.

---

## Part 1 — Create the bot on Discord

1. Open **https://discord.com/developers/applications** in your phone's browser and log in.
2. Tap **New Application**, type a name (for example "Cyan AutoMod"), tick the box, and tap **Create**.
3. In the left menu tap **Bot**.
4. Scroll down to **Privileged Gateway Intents** and turn **ON** both:
   - **Server Members Intent**
   - **Message Content Intent**
   
   Then tap **Save Changes**.
5. On the same Bot page tap **Reset Token**, confirm, and **copy the token**. Keep it secret — anyone with it controls the bot. Don't paste it into chat or into any file. (If you lose it, just reset it again.)

## Part 2 — Invite the bot to Cyan

6. In the left menu tap **OAuth2**. Under **OAuth2 URL Generator**, tick the scopes **bot** and **applications.commands**.
7. A **Bot Permissions** list appears. Tick:
   - View Channels
   - Send Messages
   - Embed Links
   - Manage Messages
   - Read Message History
   - Moderate Members
   - Kick Members
   - Ban Members
8. Copy the **Generated URL** at the bottom, open it in your browser, pick **Cyan**, and tap **Authorize**.

   Or use this link and replace CLIENT_ID with your Application ID (found on **General Information**):
   `https://discord.com/oauth2/authorize?client_id=CLIENT_ID&permissions=1099511720966&scope=bot%20applications.commands`

9. **Put the bot's role near the top.** In Discord go to **Server Settings → Roles** and drag the bot's role **above** the roles of the members it should moderate. Discord only lets a bot timeout, kick, or ban people whose highest role is below its own role.

## Part 3 — Fill in the settings

10. Open **config.py** (you can edit it on GitHub after uploading, see Part 4). To get IDs: in the Discord app go to **User Settings → Advanced → Developer Mode** and turn it on. Then long-press a channel, role, or person and tap **Copy ID**.

    Fill in:
    - `LOG_CHANNEL_ID` — the ID of a private staff channel where the bot posts what it did.
    - `HELP_CHANNEL_ID` — your help or ticket channel (used by /ticket and /help).
    - `EXEMPT_ROLE_IDS` — roles that skip all rules, like admin. Example: `[123456789, 987654321]`. **You, the server owner, are always exempt automatically.**
    - `STAFF_ROLE_IDS` — your moderator/admin roles, so the bot knows who counts as staff for the "don't ping staff" rule.
    - `GUILD_ID` — your server ID (optional, but makes slash commands appear right away).
    - `INSTANT_BAN_WORDS` — **important:** add the slurs and hate-speech words the bot should catch. They follow the normal warning, timeout, ban ladder (set `HATE_SPEECH_INSTANT_BAN = True` if you ever want instant bans). They were left out on purpose. Write them in lowercase inside quotes, for example `INSTANT_BAN_WORDS = ["word1", "word2"]`.
    - Optional: `PROMO_ALLOWED_CHANNEL_IDS` (channels where self-promo is allowed), `CHANNEL_RULES` (on-topic rules per channel), and any word lists.

    **Don't** put your token in config.py. It goes into Railway in Part 4.

## Part 4 — Put the bot online 24/7 (Railway)

11. Make a GitHub repository:
    - Go to **https://github.com**, sign up or log in, tap **+ → New repository**, name it `cyan-modbot`, and tap **Create**.
    - Tap **uploading an existing file** (or **Add file → Upload files**), choose `bot.py`, `config.py`, `requirements.txt` and `Procfile`, then tap **Commit changes**.
    - To change config later: open config.py on GitHub, tap the pencil icon, edit, and **Commit changes**. Railway redeploys by itself.
12. Go to **https://railway.app** and sign in with GitHub.
13. Tap **New Project → Deploy from GitHub repo** and pick `cyan-modbot`.
14. Open the service → **Variables** → **New Variable**:
    - Name: `DISCORD_TOKEN`
    - Value: the token you copied in step 5.
    
    Save it. The bot restarts.
15. Open **Deployments / Logs**. You should see `Logged in as Cyan AutoMod ...` (or your bot's name). The bot is now online all the time, and you don't need a PC.

**Keeping strikes saved:** Railway may wipe files when it redeploys. To keep strikes and age-verified members, add a **Volume** to the service (right-click the service → **Attach Volume**) mounted at `/data`, and set `DATABASE_FILE = "/data/cyan_modbot.db"` in config.py.

**Other hosts (short version):** any host that runs Python works. Upload the same files, set the `DISCORD_TOKEN` variable, and use the start command `python bot.py`. Examples are Render (Background Worker) and a cheap VPS. Free hosts often go to sleep, so check that yours stays on.

## Part 5 — Test it

Use a **second account or a friend who is not the owner and has no exempt role**. The owner is exempt from everything, so testing on your own account won't trigger anything.

1. Type `discord.gg/test123` → the message is deleted, and the user gets **strike 1** (a warning saying a timeout is next).
2. Type `SKIBIDI RIZZ` → **strike 2**, a 1-hour timeout.
3. Check your log channel: each action should appear there as a card.
4. Type `/strikes @user` to see the strikes, and `/clearstrikes @user` to reset them. Use `/untimeout @user` to remove a timeout.
5. Type `/rules` in your rules channel to post the rules.

## Commands

| Command | Who | What it does |
|---|---|---|
| /warn @user [reason] | Staff | Adds a strike (follows the ladder) |
| /strikes @user | Staff | Shows active strikes |
| /clearstrikes @user | Staff | Clears strikes |
| /timeout @user minutes [reason] | Staff | Times out a member |
| /untimeout @user | Staff | Removes a timeout |
| /kick @user [reason] | Staff | Kicks |
| /ban @user [reason] | Staff | Bans |
| /underage @user [evidence] | Staff | Bans someone for being under 13 |
| /unban user_id | Staff | Unbans and clears strikes |
| /agecheck @user | Staff | Asks a member to confirm their age |
| /rules | Staff | Posts the server rules |
| /report @user reason [details] | Everyone | Reports someone to the log channel (for example DM ads) |
| /ticket or /help | Everyone | Tells members to use the help/ticket channel instead of DMing staff |

"Staff" means the owner, anyone with Administrator / Manage Server / Moderate Members / Ban Members, and anyone with a staff or exempt role.

## How punishments work

- **Every rule break** deletes the message, adds **one strike**, posts a short notice that deletes itself, DMs the person, and logs to the log channel.
  - Strike 1 → warning ("a timeout is next")
  - Strike 2 → 1 hour timeout
  - Strike 3 → ban
  
  This includes cussing, disrespect toward staff, pinging staff or the owner, spam, brain rot, promo links, and not answering an age check. Change the steps in `STRIKE_LADDER`.
- **Hate speech, slurs, bullying, and severe harassment** → same ladder as everything else (warning, 1-hour timeout, ban). Can be switched to instant ban in `config.py`.
- Strikes older than **30 days** stop counting.
- **The server owner** and anyone with an exempt role skip all automatic rules.

## Age check (13+)

- If a message looks like it came from a young member ("im 10", "in 5th grade", "my mom said", "elementary school"), or staff uses `/agecheck @user`, the bot asks the member for their age and waits **10 minutes**.
- No answer → a strike on the normal ladder.
- Answers under 13 → logged and **banned** (change with `UNDERAGE_ACTION` to "kick" or "flag").
- Answers 13 or older → marked verified and never asked again.

## Limits to know about

- **DMs can't be watched.** Discord doesn't let bots read private messages between members, so "don't DM staff" and "no DM advertising" can't be enforced automatically. Members can use `/report`, and `/ticket` points them to the help channel.
- **Age can't be detected for sure.** The age check relies on what people say. Someone can lie, so staff can still use `/underage`.
- **False positives are possible.** Words like "ohio", "sigma", "ratio", or "damn" can show up in normal chat, and ALL-CAPS jokes can look like caps abuse. Remove words from the lists in config.py if they cause problems.
- The bot can't punish people whose top role is above its role, and it can't punish the server owner.
- Images and stickers aren't scanned for words, only text.
