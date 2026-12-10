<h1 align="center">🎬 Goflix Bot</h1>

<p align="center">
  <b>Search. Verify. Watch.</b><br>
  A Telegram movie & series bot with instant search, premium plans, streaming and a built-in web app.
</p>

---

## 📖 About

**Goflix Bot** is a Pyrogram-based Telegram media filter bot. Admins upload movies and series to their file channels; the bot saves every file in a database and lets users find them by typing a name in a group or in the bot. Free users unlock files with a quick daily verification, and premium users skip it, get direct files, stream/download links and more.

Goflix also runs a **second bot (the Goflix Admin Bot)** that takes payment screenshots, checks them with OCR and grants premium automatically, and a **web server** that hosts the stream player, the Goflix web app, the payment helper pages and the Goflix verification pages.

---

## ✨ Feature Overview

| Area | What you get |
|---|---|
| 🔎 **Smart search** | Prefix-first results, typo correction, "did you mean" suggestions, language / season / episode / quality / year filters |
| 📥 **File delivery** | Files sent in the bot's PM with a custom caption, auto-deleted after a few minutes |
| ✅ **Daily verification** | One short verification per day for free users, with bypass detection |
| 🌐 **Goflix own shortener** | Self-hosted 3-page verification flow that takes over automatically when the outside shortener is slow or down |
| 💎 **Premium plans** | UPI QR, UPI app buttons, Telegram Stars, promo codes, referrals, login sharing and premium transfer |
| 🤖 **Auto payment approval** | Screenshot OCR, amount / time / payee checks, duplicate-screenshot protection, admin appeal flow |
| ⏭️ **Next Episode** | "Last watched + Next Episode" card after every episode |
| ▶️ **Stream & Download** | Browser player and direct links that open in VLC / MX Player |
| 📱 **Goflix Web App** | Netflix-style Mini App: trending, genres, search, watchlist, continue watching, built-in player |
| 🛡️ **Goflix Guard** | Group moderation: link / forward / long-message / bad-word guard with warn → mute → ban |
| 📢 **Channel automation** | Auto-indexing, movie update posts with posters and trailers, `/post` post builder |
| 🗄️ **Multiple databases** | Add database after database as free clusters fill up, nothing to migrate |
| 📣 **Own ads** | Manage banner / video ads on the Goflix verification pages straight from Telegram |
| 🧰 **Extra tools** | Rename, lyrics, song / video download, TTS, paste, fonts, fun commands and more |

---

## 🧭 How It Works (User Journey)

1. **Search.** A user types a movie or series name in a group (or in the bot, if they have premium).
2. **Results.** The bot answers with the matching files as buttons (or text), with IMDb details, plus choose-by-language / season / quality / episode / year buttons and a **Send All** button.
3. **Get the file.** Tapping a file opens the bot with that file ready.
4. **Verify or go premium.**
   - **Free user:** completes one verification (shortener or the Goflix verification pages). It stays valid for the rest of that day.
   - **Premium user:** gets the file straight away, no verification.
5. **Enjoy.** The file arrives in the bot's PM. It is deleted automatically after a few minutes (default 3, set by `FILE_DELETE_MINUTES`), so forward or save it first. After an episode, a **Next Episode** card appears.

---

## 🔎 Search & Results

- **Prefix first.** Files whose title starts with what the user typed come first (newest first, HD before CAM / PreDVD). Related files that only contain the name come after them instead of being hidden.
- **Channel / site names are ignored.** `[site] kantara`, `Tamil Blasters Kantara`, `www site cc Kantara` all count as `kantara`.
- **Typo correction.** If nothing is found, the bot finds the closest title that really exists in the library (`kanthara` → `kantara`, `dhurandar` → `dhurandhar`, `spiderman` → `spider man`). One clear typo is corrected and searched straight away. Otherwise up to 5 **did-you-mean** buttons are shown, and every one is a title that exists in the library. Suggestions delete themselves after about 30 seconds.
- **Filters.** Language (Malayalam, Tamil, Hindi, English, Telugu, Kannada, Multi Audio), Season, Episode, Quality (quality is judged by file size, not by the tag in the file name), Year and a **Series** view. Choosing one narrows the list and a Back button returns to the exact screen.
- **Result style.** Per-group setting: buttons or text, number of buttons, IMDb card on / off, spell-check on / off, auto-delete of results on / off.
- **Speed.** The first results show immediately while the full scan finishes in the background.
- **Search by IMDb or inline.** `/imdb` shows movie details; inline mode lets users search from any chat.
- **Group privacy.** If a user deletes the movie name they typed in the group, the bot's result stops showing their name and shows **Goflix Private** instead.

---

## ✅ Verification & the Goflix Own Shortener

**Daily verification.** Free users verify once per day. A verification completed faster than `MIN_VERIFY_SECONDS` (default 50 s) is flagged as a bypass and rejected. Premium users never see verification. You can show who is verified today with `/verification`.

**Outside shortener.** The bot can create short verification links with a configured shortener provider. A second shortener can be chained.

**Goflix own shortener.** A self-hosted 3-page verification flow on the same web server as the stream pages:

| Page | What the user sees |
|---|---|
| **1** | Built-in captcha (no outside service, no keys) |
| **2** | Ad slots, a "Contact Goflix Admin" box and a **15 second** wait, then a hint arrow pointing to **Continue** |
| **3** | A **video or photo** on top, a small game, ad columns and a **30 second** wait |
| **End** | "Thank you for choosing Goflix" and a redirect to the bot (works in the Telegram Mini App, the in-app browser and normal browsers) |

- The waits are enforced **on the server** with signed tickets, so editing the page or timer in the browser does not skip them.
- Links work for 24 hours.
- **Modes** (switch live with `/own_shortener`):
  - `auto` (default): the outside shortener is used. When it is **down or slower than 5 seconds**, the Goflix pages are used automatically and the bot goes back to the outside shortener when it is fast again.
  - `on`: always use the Goflix pages.
  - `off`: never use the Goflix pages.
- A background **health check** tests the outside shortener's link at most once a minute and re-tests every 2 minutes while it is marked slow.

---

## 📣 Own Ads (Goflix verification pages)

Admins manage the ads on the Goflix verification pages from the bot, in private chat. No redeploy is needed, changes go live in about 20 seconds.

| Slot command | Where it shows |
|---|---|
| `/ads_p21` | Page 2 top banner |
| `/ads_p22` | Page 2 bottom banner |
| `/ads_p30` | Page 3 top: a **video** (plays on the page, muted, with a sound button, up to about 10 MB) and / or a **photo** shown when there is no video |
| `/ads_p31` / `/ads_p32` | Page 3 left / right column |
| `/ads_p33` | Page 3 bottom banner |
| `/ads_head` | A script placed in the page `<head>` (raw code only) |

**How to fill a slot:**

1. Send a **photo** with the caption `/ads_p21 <your link>` (the link is optional), or reply to a photo with the command.
2. `/ads_p21 <image link> <click link>`: first link is the image, second is where a tap opens.
3. `/ads_p21 <a href="..."><img src="..."></a>`: anything that starts with `<` is used as raw ad-network code.
4. **Video** (page 3 top): send a video with the caption `/ads_p30 <your link>`, or reply to a video with the same command.

`/ads` shows every slot. `/ads_clear p21` empties one slot (`/ads_clear all` empties everything, `/ads_clear p30video` removes only the video).

---

## 💎 Premium

### What premium gives

- ✅ No verification, no shortener links
- ✅ Direct files
- ✅ Private-chat search (search inside the bot, not only in groups)
- ✅ **Stream & Download** links with multi-player support
- ✅ **Audio & Subs info** for a file
- ✅ **Unlimited Next Episode** (free users get a few per search)
- ✅ Priority movie requests (marked for fast handling)
- ✅ Full access to the Goflix web app player

> If `PREMIUM_AND_REFERAL_MODE` is turned off, the premium system is off completely and every user gets all premium features.

### Plans & pricing

Four plans: **1 Week, 1 Month, 3 Months, 6 Months**. Prices are changed live by admins and can include short offers.

- `/plan_rate` sets the selling price of each plan.
- `/plan_standard` sets the regular price. A plan sold **below** its standard price is an **offer**: the standard price is shown struck through and **each user can use a given offer only once**. A brand-new offer is available to everyone again.
- Star prices (Telegram Stars) are set in the environment variables.

### Paying

| Method | How it works |
|---|---|
| **UPI QR** | `/plan` → pick a plan → the bot draws a fresh QR with that plan's current price already filled in |
| **UPI app buttons** | PhonePe / GPay / Paytm / Navi buttons open the app through a signed page: the amount can't be edited and the payee is always your UPI ID |
| **Telegram Stars** | `/planstars` → instant premium, no screenshot needed |
| **Promo code** | `/redeem CODE` |
| **Referral** | Share your referral link (see below) |

### 🤖 Automatic screenshot approval (Goflix Admin Bot)

After a UPI payment the user sends the screenshot to the **Goflix Admin Bot**. The bot reads it with OCR (OCR.space first, Google Vision if configured, Tesseract as the last resort, with a hard time limit so users never wait for minutes) and checks the **amount, time and payee name**:

| Result | What happens |
|---|---|
| ✅ **Exact match** (amount equals the plan price, paid within the last hour, payee name matches) | Premium is granted instantly. A record-only copy goes to the log channel |
| ❌ **Clear mismatch** (an amount was read and it is not the plan's current price) | Auto-rejected with an **Appeal to admin** button |
| ⚠️ **Unclear** (amount not readable, old date, payee not detected) | Sent to the log channel with **Approve / Reject** buttons and pinned, so it can't get buried |

Extras: status-bar numbers (like battery %) are ignored when reading amounts. **The same payment can unlock premium only once**, even if a friend forwards or re-uploads the screenshot (checked by transaction ID, file hash and amount-plus-time). A new approval is **added on top** of remaining premium time. Any other message sent to the Admin Bot is relayed to the admins, and their reply goes back to the user.

### 🎁 Referral

`/start` carries a personal referral link. When a new user joins with it, the **referrer gets premium (default 1 week)** and the **new user gets 3 days**. Existing premium time is extended, never shortened. Users can't use their own link.

### 🎟️ Promo codes

Admins create codes with `/gen_promo`. Users redeem them with `/redeem CODE` or by opening a promo link. Codes can be single-use or multi-use, have an expiry, be locked to one user, and each person can use a code only once (too many wrong tries causes a short block).

### 🔑 Login sharing & transfer

- `/login`: the premium owner sees a **login code**, the accounts logged in (default max 2) and can generate / revoke the code or log an account out. Another account sends `/login`, enters the code, and uses the owner's premium. The owner is told about every new login. Codes last 15 minutes by default.
- `/premium_transfer user_id [days]`: give some of your premium days (you keep the rest), or your **full remaining premium** if you don't give days.

### ⏰ Reminders

The bot messages users before their premium ends and when it expires. Admins can add days to **every** active premium user at once with `/extend_premium` (useful after downtime).

---

## ⏭️ Next Episode

After every episode file, a separate **Last watched + Next Episode** card is posted. Only one card per user exists at a time.

- **Next** goes S13E3 → S13E4 with the same language and similar size / quality. If that exact quality is missing it picks the closest available file. After a season's last episode it moves to the next season's episode 1.
- `/last` shows the last watched episode with a Next button. `/nextstatus` shows the remaining free Next uses.
- **Free users:** a limited number of Next uses in a row (default 2, set by `FREE_NEXT_LIMIT`); searching again resets it. **Premium:** unlimited.
- Storage is kept tiny: only the last file ID per user is saved.

---

## ▶️ Stream, Download & the Goflix Web App

- **Stream & Download links** (premium): every file can generate a watch page, a download link and direct links for **VLC / MX Player**, with full seek support.
- **Goflix Web App** (a Telegram Mini App served by the bot's web server): browse **Trending, Popular, Upcoming and Genres**, search the library, keep a **Watchlist**, and **Continue Watching** where you left off. The built-in player lets you switch **language, quality, speed and volume**, goes fullscreen, and opens VLC / MX Player. Premium is checked with the user's Telegram login, so it can't be faked.
- **Health & diagnostics.** A diagnostics endpoint helps find out whether a slow stream is Telegram-to-server or server-to-phone.

---

## 📨 Requests

Users can request a title with `/request name` or `#request name` in a group or in the bot (minimum 3 characters). The request goes to the request channel for admins. **Premium requests are marked** for fast handling. Admins see options to mark a request available / unavailable and the requester is notified.

---

## 👥 Group Tools

- **Connections.** Group admins link a group to their PM with `/connect` so they can manage it from private chat.
- **Group settings** (`/settings`): result page (button / text), protect content, IMDb, spell check, welcome message, auto-delete (10 minutes), auto-filter, max buttons, ShortLink, and open files **here** or **in PM**.
- **Custom IMDb template** per group with `/set_template`.
- **Manual filters.** `/filter` adds keyword → reply filters per group, `/filters` lists them, `/del` and `/delall` remove them. Bot admins have **global filters** (`/gfilter`) that work in every group.
- **Force Subscribe.** A global channel plus per-group `/fsub`. In **request-to-join mode** the bot sends the file automatically after the user's join request, with a **Try Again** button. `/nofsub` turns it off in a group. **Auto Approve** can approve new join requests.
- **Group shortlink.** Each group can set its own shortener (`/shortlink`) with a tutorial link, and turn it on / off.
- **Logs.** New users, new groups, who added the bot and who promoted it to admin are posted to the log channel.

### 🛡️ Goflix Guard (group moderation)

Turn it on in a group with `/guard on`, then manage it from your PM with `/guardsettings`.

| Trigger | Default |
|---|---|
| 🔗 Block links | ✅ |
| 📨 Block forwarded messages | ✅ |
| 📝 Block long messages (word limit 100) | ✅ |
| 🚫 Block bad words (your own list) | ✅ |
| 🔘 Block join / promo buttons | ✅ |

**Violation flow:** Warn 1 → mute 30 min · Warn 2 → mute 3 h · Warn 3 → **ban** (and a private notice to the user). Durations and the word limit are adjustable. Calling admins with `@admin` / `#admin` is never punished. Group admins are exempt.

---

## 📢 Channel Automation (for admins)

- **Auto-indexing.** Anything uploaded to a configured file channel is saved to the database automatically. `/index` indexes older posts (send the last post link or forward the last message; use `/setskip` to skip a number of messages).
- **Delete channel.** Forward or post a file in a delete channel and it is removed from the database.
- **Movie update posts.** When new files arrive, an update is posted to the update channel with poster, rating and a trailer when available (TMDB, with portrait or landscape poster, link-preview mode and trailer retry). Switch it with `/movie_update on|off`.
- **Post builder.** `/post Movie Name` builds a custom post with templates, watermark, languages / qualities / OTT lines, custom poster and buttons.
- **Batch & links.** `/link` and `/batch` make shareable links for one post or many posts.

---

## 🗄️ Multiple Databases

When one free database cluster fills up, add another. **Nothing has to be copied or migrated.**

- New data (users, premium, payments, verification, indexed files) is written to the **first** database, in order, that still has space. Full ones are skipped automatically.
- Old data is still read from full databases and moves to a free one the first time it changes.
- Use `/dbcheck` to see every database, how full it is, and where new data goes. `/stats` shows file counts and storage per database.

---

## 🧰 Extra Tools

Rename files with custom caption and thumbnail (when rename mode is on), lyrics, song and video download, text-to-speech, paste, JSON, stylish fonts, aesthetic text, password generator, sticker ID, share-text links, an AI question command and small fun games. See the command tables below.

---

# 📜 Commands

### 👤 Roles

| Role | Who |
|---|---|
| **User** | Anyone using the bot |
| **Premium user** | A user with active premium |
| **Group admin** | A Telegram admin of the group (some commands also work in PM after `/connect`) |
| **Bot admin** | Anyone listed in the `ADMINS` variable |
| **Owner** | The person in `OWNER_ID` (the first `ADMINS` entry if not set) |

---

## 👤 User Commands

| Command | What it does |
|---|---|
| `/start` | Open the bot. Also handles file links, batch links, verification links, referral links and promo links |
| `/plan` | See premium plans and pay (UPI QR / UPI apps / Stars) |
| `/planstars` | Pay for premium with Telegram Stars |
| `/myplan` | Check your premium status and time left |
| `/redeem CODE` (or `/promo`) | Redeem a promo code (private chat) |
| `/login` | Log in to a friend's shared premium, or manage your own login code and devices |
| `/premium_transfer user_id [days]` | Give some or all of your premium to someone |
| `/request name` (or `#request name`) | Request a movie or series |
| `/last` | Show your last watched episode with a Next button |
| `/nextstatus` | See how many free Next Episode uses you have left |
| `/imdb name` (or `/search name`) | Get IMDb details for a title |
| `/id` | Get Telegram IDs (you, a chat, a replied user) |
| `/info` | Get information about a user |
| `/stream` | Send a file and get its stream and download link (when stream mode is on) |
| `/alive` · `/ping` | Check that the bot is awake |

## 🧰 Extra Tools (everyone)

| Command | What it does |
|---|---|
| `/rename` | Rename a file *(rename mode must be on)* |
| `/set_caption` · `/see_caption` · `/del_caption` | Save, view or delete your custom caption for renamed files |
| `/set_thumb` · `/view_thumb` · `/del_thumb` | Save, view or delete your thumbnail for renamed files |
| `/song` (or `/mp3`) | Download a song as audio |
| `/video` (or `/mp4`) | Download a video from a link |
| `/lyrics` | Get song lyrics |
| `/tts` | Convert text to speech |
| `/telegraph` | Make a telegraph link for a file under 5 MB |
| `/paste` (or `/tgpaste`, `/pasty`) | Paste text and get a link |
| `/json` (or `/js`) | Get the JSON of a message |
| `/written filename` | Reply to a text to save it as a file |
| `/font` | Get a word in different font styles |
| `/stickerid` | Get a sticker's ID |
| `/share_text` (or `/share`, `/sharetext`) | Make a share link for your text |
| `/genpassword` (or `/genpw`) | Generate a strong password |
| `/openai question` | Ask the AI |
| `/ae text` | Aesthetic text |
| `/throw` (or `/dart`) · `/roll` (or `/dice`) · `/luck` (or `/cownd`) · `/goal` (or `/shoot`) · `/runs` | Fun games and messages |
| `/link` · `/plink` · `/batch` · `/pbatch` | Make shareable links (everyone when the public file store is on, otherwise admins only) |
| `/clone` · `/deleteclone` | Create or delete your own clone bot *(clone mode must be on)* |

---

## 🧑‍💼 Group Admin Commands

Work in the group, or in PM after `/connect`.

| Command | What it does |
|---|---|
| `/connect` · `/disconnect` · `/connections` | Link a group to your PM, unlink it, or list your connections |
| `/settings` | Open the group settings panel |
| `/set_template` | Set a custom IMDb template for the group |
| `/filter` (or `/add`) | Add a manual filter |
| `/filters` (or `/viewfilters`) | List the group's filters |
| `/del` · `/delall` | Delete one filter or all filters |
| `/fsub channel_id` · `/nofsub` | Set or remove force-subscribe for the group |
| `/shortlink url api` | Set the group's shortener |
| `/setshortlinkon` · `/setshortlinkoff` | Turn the group shortener on or off |
| `/shortlink_info` | Show the group's shortener and tutorial details |
| `/set_tutorial link` · `/remove_tutorial` | Set or remove the "how to open" tutorial link |

### 🛡️ Goflix Guard (group admins)

| Command | What it does |
|---|---|
| `/guard on` · `/guard off` | Enable or disable the guard |
| `/guardsettings` | Open the full settings panel in PM |
| `/guardhelp` (or `/ghelp`) | Show the guard commands |
| `/mute minutes` · `/mute @user minutes` | Mute a user (reply or username) |
| `/unmute` · `/unmute @user` | Unmute |
| `/ban reason` · `/ban @user reason` | Ban a user from the group |
| `/unban` · `/unban @user` | Unban |
| `/warns @user` | See a user's warns (sent to PM) |
| `/resetwarns @user` | Clear a user's warns |
| `/bannedusers` | View the guard's banned list in PM |
| `/addword word1, word2, a phrase` | Add bad words |
| `/removeword word` | Remove bad words |
| `/bannedwords` (or `/badwords`) | List the bad words |

---

## 🔧 Bot Admin Commands (`ADMINS`)

### Premium & payments
| Command | What it does |
|---|---|
| `/add_premium user_id time` | Give premium. Time examples: `10day`, `1month`, `1year`, `1hour`, `30min` |
| `/remove_premium user_id` | Remove a user's premium |
| `/extend_premium days [reason]` | Add days to **every** active premium user and notify them |
| `/premium_list` | List active premium users (paginated) |
| `/verification` | List users verified today (paginated, 15 per page) |
| `/plan_rate` | Set the UPI selling prices: 4 numbers, one per line (1 week, 1 month, 3 months, 6 months) |
| `/plan_standard` | Set the regular (standard) prices the same way, used for offers |
| `/gen_promo` | Create promo codes: `/gen_promo 7day`, `/gen_promo 7day 50`, `/gen_promo 1month count=10`, `/gen_promo 3day code=DIWALI50 uses=100`, `/gen_promo 1year for=USER_ID` (options: `uses=`, `valid=`, `count=`, `code=`, `for=`, `note=`) |
| `/promo_list` (or `/promos`) | List promo codes |
| `/promo_info CODE` | Details of one code |
| `/promo_revoke CODE` | Cancel a code |
| `/pending_payments` | *(Admin Bot)* List payment screenshots waiting for a decision |

### Files & channels
| Command | What it does |
|---|---|
| `/index` | Index files from a channel (send the last post link or forward the last message) |
| `/setskip number` | Skip a number of messages while indexing |
| `/channel` | List all connected channels |
| `/delete` | Delete one file from the database (then send the file) |
| `/deleteall` | Delete **all** indexed files (asks for confirmation) |
| `/deletefiles keyword` | Delete all files that match a keyword |
| `/movie_update on\|off` | Turn the movie update posts on or off |
| `/post movie name` | Build a custom movie post |
| `/gfilter` (or `/addg`) · `/gfilters` (or `/viewgfilters`) · `/delg` · `/delallg` | Add, list and delete **global** filters |
| `/totalrequests` · `/purgerequests` | Count or delete all join requests |

### Users, chats & broadcast
| Command | What it does |
|---|---|
| `/users` · `/chats` | List users / chats and their IDs |
| `/ban user_id [reason]` · `/unban user_id` | Ban or unban a user from using the bot |
| `/leave chat_id` | Make the bot leave a chat |
| `/disable chat_id [reason]` · `/enable chat_id` | Disable or re-enable a chat |
| `/invite chat_id` | Make an invite link for a chat |
| `/send user_id` | Reply to a message to send it privately to a user |
| `/broadcast` | Send a message to all users |
| `/grp_broadcast` | Send a message to all connected groups |

### System & Goflix pages
| Command | What it does |
|---|---|
| `/own_shortener auto\|on\|off\|status\|check\|test` | Control the Goflix own shortener, see its health, test the outside shortener, or send yourself a test link |
| `/ads` · `/ads_p21` … `/ads_p33` · `/ads_head` · `/ads_clear` | Manage ads on the Goflix pages (see **Own Ads**) |
| `/dbcheck` | Show every database, how full it is and where new data goes |
| `/logs` | Get the recent error log |
| `/nextdebug` | Debug how a file name is read for Next Episode |
| `/restart` | Restart the bot server |

---

## 👑 Owner Commands (`OWNER_ID`)

| Command | What it does |
|---|---|
| `/stats` | Full statistics: users, chats, files and storage per database (the owner can also use every Bot Admin command if listed in `ADMINS`) |

---

## 💳 Goflix Admin Bot (payments)

| Command / action | Who | What it does |
|---|---|---|
| `/start` | User | Opens the payment menu: **Submit Payment Screenshot**, **Talk to Admin** |
| `/plan` · `/myplan` | User | Same plan info as the main bot |
| Send a screenshot | User | Starts automatic checking (the bot asks which plan if you did not pick one) |
| Any other message | User | Relayed to the admins, who reply with Telegram's reply feature |
| **Approve / Reject / Appeal** buttons | Admin | Decide unclear or appealed payments |
| `/pending_payments` | Admin | List screenshots waiting for a decision |

---

# ⚙️ Configuration

All settings are **environment variables**. Set them in your host's dashboard (never commit real keys to the repository).

### Required
| Variable | Meaning |
|---|---|
| `API_ID` · `API_HASH` | Telegram API credentials |
| `BOT_TOKEN` | Main bot token |
| `ADMIN_BOT_TOKEN` | Goflix Admin Bot token (the admin bot simply doesn't start if empty) |
| `ADMINS` | Admin user IDs, separated by spaces |
| `OWNER_ID` | The owner's user ID |
| `DATABASE_URI` | Main database connection string |
| `CHANNELS` | File channels, separated by spaces |
| `LOG_CHANNEL` | Channel for logs and payment records |
| `URL` | Public address of your web server (stream, web app, verification pages) |

### Databases
`MULTIPLE_DATABASE`, `O_DB_URI`, `F_DB_URI`, `S_DB_URI`, `DB2_URI` … `DB20_URI`, `EXTRA_DB_URIS`, `PREMIUM_DB_URI`, `DATABASE_NAME`, `COLLECTION_NAME`

### Channels
`AUTH_CHANNEL`, `REQUEST_TO_JOIN_MODE`, `REQST_CHANNEL`, `SUPPORT_CHAT_ID`, `FILE_STORE_CHANNEL`, `DELETE_CHANNELS`, `INDEX_REQ_CHANNEL`, `MOVIE_UPDATE_CHANNEL`

### Premium & payments
`PREMIUM_AND_REFERAL_MODE`, `REFERAL_PREMEIUM_TIME`, `UPI_ID`, `UPI_PAYEE_NAME`, `PAYMENT_QR`, `PAYMENT_TEXT`, `STAR_RATE_WEEK`, `STAR_RATE_MONTH`, `STAR_RATE_3MONTHS`, `STAR_RATE_6MONTHS`, `STANDARD_RATE_WEEK`, `STANDARD_RATE_MONTH`, `STANDARD_RATE_3MONTHS`, `STANDARD_RATE_6MONTHS`, `OCR_SPACE_API_KEY`, `GOOGLE_VISION_API_KEY`, `OCR_BUDGET_SECONDS`, `PAYEE_NAME_HINTS`, `MAX_LOGIN_DEVICES`, `LOGIN_CODE_MINUTES`

### Verification & shortener
`VERIFY`, `VERIFY_SHORTENER_PROVIDER`, `VERIFY_SECOND_SHORTNER`, `VERIFY_TUTORIAL`, `MIN_VERIFY_SECONDS`, `SHORTLINK_MODE`, `OWN_SHORTENER_MODE`, `OWN_SHORT_WAIT_P2`, `OWN_SHORT_WAIT_P3`, `OWN_SHORT_SLOW_SECONDS`, `OWN_SHORT_PROBE_EVERY`, `OWN_LINK_TTL_HOURS`, `OWN_ADMIN_URL`, `OWN_SHORTENER_BASE`, `OWN_SHORTENER_SECRET`, `OWN_AD_P2_TOP`, `OWN_AD_P2_BOTTOM`, `OWN_AD_P3_TOP`, `OWN_AD_P3_LEFT`, `OWN_AD_P3_RIGHT`, `OWN_AD_P3_BOTTOM`, `OWN_AD_HEAD`

### Feature switches (True / False)
`AI_SPELL_CHECK`, `PM_SEARCH`, `AUTO_FFILTER`, `IMDB`, `AUTO_DELETE`, `STREAM_MODE`, `RENAME_MODE`, `CLONE_MODE`, `AUTO_APPROVE_MODE`, `PROTECT_CONTENT`, `PUBLIC_FILE_STORE`, `MOVIE_UPDATE_NOTIFICATION`, `USE_CAPTION_FILTER`, `MELCOW_NEW_USERS`

### Tuning
`FILE_DELETE_MINUTES` (default 3), `FREE_NEXT_LIMIT` (default 2), `NEXT_SAVE_LAST`, `PRIVATE_NAME`, `PRIVATE_POLL_SECONDS`, `PRIVATE_WATCH_SECONDS`, `TMDB_API_KEY`, `PORT`, `PICS`, `CUSTOM_FILE_CAPTION`

---

# 🚀 Deploy

**Requirements:** Python 3.10, a MongoDB database, and Tesseract OCR (already included in the Dockerfile) for payment screenshots.

**Docker / Koyeb (recommended).** Deploy the repository with the included `Dockerfile`, add the environment variables above, and expose the web port (`PORT`, default 8080). Set `URL` to the public address of the deployment.

**VPS**

```bash
git clone <your-repository-url>
cd <repository-folder>
pip3 install -U -r requirements.txt
# set your environment variables, then:
python3 bot.py
```

**Procfile hosts** use `web: python3 bot.py`.

After the first start, open the bot and send `/dbcheck` (databases) and `/own_shortener status` (verification) to confirm everything is healthy.

---

# 🔐 Security Notes

- Keep **every token, API key, database string and UPI detail** in environment variables. Do not leave real keys as default values in `info.py` or other files of a public repository, and rotate any key that was ever committed.
- Payment links are signed, so the amount can't be changed and the payee is always your own UPI ID.
- Verification waits and premium checks are enforced on the **server**, not in the browser.

---

# 🗂️ Project Layout

| Path | Purpose |
|---|---|
| `bot.py` | Starts the main bot, the Goflix Admin Bot and the web server |
| `info.py` | All settings and environment variables |
| `plugins/` | Main bot features (commands, search, premium, guard, shortener and ads commands, tools) |
| `plugins/Extra/` | Extra tools (rename, lyrics, song / video, TTS, paste, fun) |
| `admin_plugins/` | Goflix Admin Bot: payment approval and the screenshot amount guard |
| `database/` | Database layer (users, files, filters, connections, guard, premium sharing, promos, multi-DB) |
| `TechVJ/` | Streaming engine and web server helpers |
| `webapp/` | Goflix web app and player |
| `own_shortener.py` | Goflix verification pages, ads and shortener health check |
| `upi_qr.py` · `upi_pay.py` · `plan_pricing.py` · `payment_dedupe.py` | UPI QR and app pages, offer pricing, duplicate-payment protection |
| `smart_search.py` | Smarter search: prefix-first, typo correction |
| `private_req.py` | Group search privacy ("Goflix Private") |
| `Dockerfile` · `Procfile` · `requirements.txt` | Deployment files |

---

# 💬 Contact

- **Payments & admin support:** the Goflix Admin Bot (`@Goflix_AdminBot`)
- **Community help:** `@Goflix_Disscussion`

---

# 📄 License

Goflix Bot is built on an open-source Pyrogram media-filter base and extended by the **Goflix Team**. It is released under the **GNU General Public License v2**. See the `LICENSE` file in this repository.

<p align="center"><b>© Goflix Team</b> · Free movies & series on Telegram 🎬</p>
