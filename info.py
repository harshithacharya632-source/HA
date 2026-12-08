import re
from os import environ
from Script import script 

id_pattern = re.compile(r'^.\d+$')

# Bot information
SESSION = environ.get('SESSION', 'TechVJBot')
API_ID = int(environ.get('API_ID', ''))
API_HASH = environ.get('API_HASH', '')
BOT_TOKEN = environ.get('BOT_TOKEN', "")
plugins=dict(root="plugins")

# This is the token for @Goflix_AdminBot — a SECOND bot, run from this
# same repo/process, that handles payment screenshots and admin approve/
# reject buttons (see bot.py + admin_plugins/payment_approval.py). Get it
# from @BotFather like any other bot token. If left blank, the admin bot
# simply doesn't start — the main bot keeps working normally either way.
ADMIN_BOT_TOKEN = environ.get('ADMIN_BOT_TOKEN', "")



# This Pictures Is For Start Message Picture, You Can Add Multiple By Giving One Space Between Each.
PICS = (environ.get('PICS', 'https://files.catbox.moe/3zh1hf.jpg')).split()


# Admins & Users
ADMINS = [int(admin) if id_pattern.search(admin) else admin for admin in environ.get('ADMINS', '').split()] # For Multiple Id Use One Space Between Each.
auth_users = [int(user) if id_pattern.search(user) else user for user in environ.get('AUTH_USERS', '').split()]  # For Multiple Id Use One Space Between Each.
AUTH_USERS = (auth_users + ADMINS) if auth_users else []

# The single bot owner's Telegram user ID — used for commands (like /stats)
# that should be visible to only one person, not the whole ADMINS list.
# Falls back to the first ADMINS entry if OWNER_ID isn't set, so existing
# deployments keep working without needing a new env var right away.
OWNER_ID = int(environ.get('OWNER_ID', ADMINS[0] if ADMINS and isinstance(ADMINS[0], int) else 0))

# This Channel Is For When User Start Your Bot Then Bot Send That User Name And Id In This Log Channel, Same For Group Also.
LOG_CHANNEL = int(environ.get('LOG_CHANNEL', '-1003059886878'))

# Optional: Google Cloud Vision API key, used by admin_plugins/payment_approval.py
# as a fallback OCR engine ONLY for payment screenshots that Tesseract
# couldn't read clearly on its own (see _vision_ocr_text there) — set this
# in Koyeb's environment variables. Left blank, that fallback is simply
# skipped and the bot behaves exactly as before (Tesseract-only).
GOOGLE_VISION_API_KEY = environ.get('GOOGLE_VISION_API_KEY', '')

# Optional alternative to GOOGLE_VISION_API_KEY above — OCR.space
# (https://ocr.space/ocrapi/freekey) gives an instant free API key by
# email with NO credit card and NO billing account required, unlike
# Google Cloud Vision. If both are set, Google Vision is tried first
# (generally more accurate on stylized/colorful app screenshots) and
# this is the fallback; set only this one to skip Google Cloud entirely.
OCR_SPACE_API_KEY = environ.get('OCR_SPACE_API_KEY', '')

# This Is File Channel Where You Upload Your File Then Bot Automatically Save It In Database 
CHANNELS = [int(ch) if id_pattern.search(ch) else ch for ch in environ.get('CHANNELS', '-1002954653440 -1003605145954 -1005821620282').split()]  # For Multiple Id Use One Space Between Each.

# auth_channel means force subscribe channel.
# if REQUEST_TO_JOIN_MODE is true then force subscribe work like request to join fsub, else if false then work like normal fsub.
REQUEST_TO_JOIN_MODE = bool(environ.get('REQUEST_TO_JOIN_MODE', True)) # Set True Or False
TRY_AGAIN_BTN = bool(environ.get('https://t.me/Goflix_movie', True)) # Set True Or False (This try again button is only for request to join fsub not for normal fsub)

# This Is Force Subscribe Channel, also known as Auth Channel 
auth_channel = environ.get('AUTH_CHANNEL', '') # give your force subscribe channel id here else leave it blank
AUTH_CHANNEL = int(auth_channel) if auth_channel and id_pattern.search(auth_channel) else None

# This Channel Is For When User Request Any File Name With command or hashtag like - /request or #request
reqst_channel = environ.get('REQST_CHANNEL', '-1003346859803')
REQST_CHANNEL = int(reqst_channel) if reqst_channel and id_pattern.search(reqst_channel) else None

# This Channel Is For Index Request 
INDEX_REQ_CHANNEL = int(environ.get('INDEX_REQ_CHANNEL', LOG_CHANNEL))

# This Is Your Bot Support Group Id , Here Bot Will Not Give File Because This Is Support Group.
support_chat_id = environ.get('SUPPORT_CHAT_ID', '-1002114790010')
SUPPORT_CHAT_ID = int(support_chat_id) if support_chat_id and id_pattern.search(support_chat_id) else None

# This Channel Is For /batch command file store.
FILE_STORE_CHANNEL = [int(ch) for ch in (environ.get('FILE_STORE_CHANNEL', '-1003093212211')).split()]  # For Multiple Id Use One Space Between Each.

# This Channel Is For Delete Index File, Forward Your File In This Channel Which You Want To Delete Then Bot Automatically Delete That File From Database.
DELETE_CHANNELS = [int(dch) if id_pattern.search(dch) else dch for dch in environ.get('DELETE_CHANNELS', '-1003666449199').split()]  # For Multiple Id Use One Space Between Each.


# MongoDB information
DATABASE_URI = environ.get('DATABASE_URI', "")   # IF Multiple Database Is False Then Fill Only This Database Url.
DATABASE_NAME = environ.get('DATABASE_NAME', "harshithacharya8")
COLLECTION_NAME = environ.get('COLLECTION_NAME', 'Goflix')

MULTIPLE_DATABASE = bool(environ.get('MULTIPLE_DATABASE', True)) # Set True or False

# If Multiple Database Is True Then Fill All Three Below Database Uri Else You Will Get Error.
O_DB_URI = environ.get('O_DB_URI', "")   # This Db Is For Other Data Store
F_DB_URI = environ.get('F_DB_URI', "")   # This Db Is For File Data Store
S_DB_URI = environ.get('S_DB_URI', "")   # This Db is for File Data Store When First Db Is Going To Be Full.

# ══ MORE DATABASES (OPTIONAL) - when an Atlas cluster is full (512 MB) ═══════════════════════
# In Koyeb > Settings > Environment variables add, one by one as each cluster fills up:
#       DB2_URI, DB3_URI, DB4_URI ... up to DB20_URI     (each = a NEW Atlas cluster's connection string)
#   (or EXTRA_DB_URIS = several connection strings separated by a space)
# then Deploy. NOTHING has to be copied or migrated:
#   * NEW data (users, premium, payments, verification, indexed files ...) is written to the FIRST
#     database (in order: DATABASE_URI, ... DB2_URI, DB3_URI ...) that still has space, so they fill
#     up one after another; a full one is skipped automatically.
#   * Old data is still read from the full databases, and is moved to a free one the first time it changes.
#   * Send /dbcheck to the bot to see every database, how full it is and where new data goes.
# Not covered (small data, stays on O_DB_URI): group filters, connections, guard warnings, referral counters.
# PREMIUM_DB_URI is the OLD name of the first extra database and still works.
P_DB_URI = environ.get('PREMIUM_DB_URI', "")

# Movie Notification & Update Settings
# ============================
MOVIE_UPDATE_NOTIFICATION = bool(environ.get('MOVIE_UPDATE_NOTIFICATION', True))  # Notification On (True) / Off (False)
MOVIE_UPDATE_CHANNEL = int(environ.get('MOVIE_UPDATE_CHANNEL', '-1004370449561'))  # Notification of sent to your channel
DREAMXBOTZ_IMAGE_FETCH = bool(environ.get('DREAMXBOTZ_IMAGE_FETCH', True))  # On (True) / Off (False)
LINK_PREVIEW = bool(environ.get('LINK_PREVIEW', False)) # Shows link preview in notification msg instead of image
ABOVE_PREVIEW = bool(environ.get('ABOVE_PREVIEW', True)) # Shows link preview above the text in notification msg if True else below the msg
TMDB_API_KEY = environ.get('TMDB_API_KEY', '85816d9c527e849780eee00c4d368a6c') # preffer to use your own tmdb API Key get it from https://www.themoviedb.org/settings/api
TMDB_POSTER = bool(environ.get('TMDB_POSTER', True)) # Shows TMDB poster in notification msg
LANDSCAPE_POSTER = bool(environ.get('LANDSCAPE_POSTER', True)) # Shows landscape poster in notification msg


# Premium And Referal Settings
PREMIUM_AND_REFERAL_MODE = bool(environ.get('PREMIUM_AND_REFERAL_MODE', True)) # Set Ture Or False

# If PREMIUM_AND_REFERAL_MODE is True Then Fill Below Variable, If Flase Then No Need To Fill.
REFERAL_COUNT = int(environ.get('REFERAL_COUNT', '1')) # number of referal count
REFERAL_PREMEIUM_TIME = environ.get('REFERAL_PREMEIUM_TIME', '1week') # time in week, day, month.

# 💳 Dynamic UPI QR: a fresh QR per plan with that plan's current price as the amount.
# Set UPI_ID (e.g. yourname@okhdfcbank) in the environment / Koyeb variables.
# Your BharatPe merchant UPI id. It is used for the QR codes, the UPI app buttons, the payment text and the payee check.
UPI_ID = environ.get('UPI_ID', 'BHARATPE2Z0M0A9L0L06155@unitype').strip()
# Name put inside the QR. NOTE: UPI apps show the name the BANK has registered for the UPI ID
# (your own name for a personal UPI ID); a custom business name only shows for a merchant UPI ID.
UPI_PAYEE_NAME = environ.get('UPI_PAYEE_NAME', 'HARSHITH').strip()


def _make_static_upi_qr():
    """Static QR (no amount) for YOUR UPI id, drawn at start-up from UPI_ID - so there is no picture to upload
    and it can never show an old UPI id. Used wherever the bot sends the plain payment QR picture."""
    try:
        import os, tempfile
        from urllib.parse import quote
        import segno
        link = f"upi://pay?pa={UPI_ID}&pn={quote(UPI_PAYEE_NAME or 'Goflix', safe='')}&cu=INR&tn={quote('Goflix Premium', safe='')}"
        path = os.path.join(tempfile.gettempdir(), "goflix_payment_qr.png")
        segno.make(link, error="m", micro=False).save(path, kind="png", scale=10, border=4, dark="#000000", light="#ffffff")
        return path
    except Exception as e:
        print(f"[info.py] could not draw the payment QR: {e}")
        return ""


# Set PAYMENT_QR in Koyeb only if you want to show your own picture instead of the generated QR.
PAYMENT_QR = environ.get('PAYMENT_QR', '').strip() or _make_static_upi_qr()

PAYMENT_TEXT = environ.get('PAYMENT_TEXT', '<b>- ᴀᴠᴀɪʟᴀʙʟᴇ ᴘʟᴀɴs - \n\n{plan_rates}\n\n🎁 ᴘʀᴇᴍɪᴜᴍ ғᴇᴀᴛᴜʀᴇs 🎁\n\n○ ɴᴏ ɴᴇᴇᴅ ᴛᴏ ᴠᴇʀɪғʏ\n○ ɴᴏ ɴᴇᴇᴅ ᴛᴏ ᴏᴘᴇɴ ʟɪɴᴋ\n○ ᴅɪʀᴇᴄᴛ ғɪʟᴇs\n○ ᴀᴅ-ғʀᴇᴇ ᴇxᴘᴇʀɪᴇɴᴄᴇ\n○ ʜɪɢʜ-sᴘᴇᴇᴅ ᴅᴏᴡɴʟᴏᴀᴅ ʟɪɴᴋ\n○ ᴍᴜʟᴛɪ-ᴘʟᴀʏᴇʀ sᴛʀᴇᴀᴍɪɴɢ ʟɪɴᴋs\n○ ᴜɴʟɪᴍɪᴛᴇᴅ ᴍᴏᴠɪᴇs & sᴇʀɪᴇs\n○ ꜰᴜʟʟ ᴀᴅᴍɪɴ sᴜᴘᴘᴏʀᴛ\n○ ʀᴇǫᴜᴇsᴛ ᴡɪʟʟ ʙᴇ ᴄᴏᴍᴘʟᴇᴛᴇᴅ ɪɴ 1ʜ ɪꜰ ᴀᴠᴀɪʟᴀʙʟᴇ\n\n✨ ᴜᴘɪ ɪᴅ - <tg-spoiler><code>__UPI_ID__</code></tg-spoiler>\n\nᴄʟɪᴄᴋ ᴛᴏ ᴄʜᴇᴄᴋ ʏᴏᴜʀ ᴀᴄᴛɪᴠᴇ ᴘʟᴀɴ /myplan\n\n💢 ᴍᴜsᴛ sᴇɴᴅ sᴄʀᴇᴇɴsʜᴏᴛ ᴀғᴛᴇʀ ᴘᴀʏᴍᴇɴᴛ\n\n‼️ ᴀғᴛᴇʀ sᴇɴᴅɪɴɢ ᴀ sᴄʀᴇᴇɴsʜᴏᴛ ᴘʟᴇᴀsᴇ ɢɪᴠᴇ ᴜs sᴏᴍᴇ ᴛɪᴍᴇ ᴛᴏ ᴀᴅᴅ ʏᴏᴜ ɪɴ ᴛʜᴇ ᴘʀᴇᴍɪᴜᴍ</b>')
PAYMENT_TEXT = PAYMENT_TEXT.replace('__UPI_ID__', UPI_ID)   # the UPI id in the /plan text always follows UPI_ID

# Telegram Stars (XTR) instant-premium settings. Amounts are in Stars, one
# per plan key — matches the same plan keys used by PLAN_RATES (week,
# month, 3months, 6months). No provider token is needed for Stars.
STAR_PLAN_RATES = {
    "week": int(environ.get('STAR_RATE_WEEK', '17')),
    "month": int(environ.get('STAR_RATE_MONTH', '45')),
    "3months": int(environ.get('STAR_RATE_3MONTHS', '120')),
    "6months": int(environ.get('STAR_RATE_6MONTHS', '220')),
}
STAR_PLAN_LABELS = {"week": "1 Week", "month": "1 Month", "3months": "3 Months", "6months": "6 Months"}

# 🏷️ STANDARD (regular) UPI price of each plan, in rupees. A plan whose selling price
# (set with /plan_rate) is BELOW its standard price is "on offer": /plan shows the
# standard price struck through, and each user can use that offer only ONCE.
# Can also be changed live from Telegram with /plan_standard (no redeploy needed).
STANDARD_PLAN_RATES = {
    "week": environ.get('STANDARD_RATE_WEEK', '15'),
    "month": environ.get('STANDARD_RATE_MONTH', '40'),
    "3months": environ.get('STANDARD_RATE_3MONTHS', '110'),
    "6months": environ.get('STANDARD_RATE_6MONTHS', '200'),
}
STAR_PLAN_SECONDS = {"week": 7 * 86400, "month": 30 * 86400, "3months": 90 * 86400, "6months": 180 * 86400}


# Clone Information : If Clone Mode Is True Then Bot Clone Other Bots.
CLONE_MODE = bool(environ.get('CLONE_MODE', False)) # Set True or False
CLONE_DATABASE_URI = environ.get('CLONE_DATABASE_URI', "") # Necessary If clone mode is true
PUBLIC_FILE_CHANNEL = environ.get('PUBLIC_FILE_CHANNEL', '') # Public Channel Username Without @ or without https://t.me/ and Bot Is Admin With Full Right.


# Links
GRP_LNK = environ.get('GRP_LNK', 'https://t.me/+J1-eEmJSScU2M2Fl')
CHNL_LNK = environ.get('CHNL_LNK', 'https://t.me/trendi_Backup')
SUPPORT_CHAT = environ.get('SUPPORT_CHAT', 'Goflix_Disscussion') # Support Chat Link Without https:// or @
OWNER_LNK = environ.get('OWNER_LNK', 'https://t.me/Goflix_AdminBot')

# True Or False
AI_SPELL_CHECK = bool(environ.get('AI_SPELL_CHECK', True))
PM_SEARCH = bool(environ.get('PM_SEARCH', True))
BUTTON_MODE = bool(environ.get('BUTTON_MODE', True))
MAX_BTN = bool(environ.get('MAX_BTN', True))
IS_TUTORIAL = bool(environ.get('IS_TUTORIAL', False))
IMDB = bool(environ.get('IMDB', True))
AUTO_FFILTER = bool(environ.get('AUTO_FFILTER', True))
AUTO_DELETE = bool(environ.get('AUTO_DELETE', True))
# Minutes after which a delivered movie/series file is deleted from the user's PM (was fixed at 1 minute)
FILE_DELETE_MINUTES = int(environ.get('FILE_DELETE_MINUTES', 3))
LONG_IMDB_DESCRIPTION = bool(environ.get("LONG_IMDB_DESCRIPTION", True))
SPELL_CHECK_REPLY = bool(environ.get("SPELL_CHECK_REPLY", True))
MELCOW_NEW_USERS = bool(environ.get('MELCOW_NEW_USERS', True))
PROTECT_CONTENT = bool(environ.get('PROTECT_CONTENT', False))
PUBLIC_FILE_STORE = bool(environ.get('PUBLIC_FILE_STORE', True))
NO_RESULTS_MSG = bool(environ.get("NO_RESULTS_MSG", True))
USE_CAPTION_FILTER = bool(environ.get('USE_CAPTION_FILTER', True))


# Token Verification Info :
VERIFY = bool(environ.get('VERIFY', False))

# ============ VERIFY SHORTENER PROVIDERS ============
# Which one is currently active: "linkskito" or "shortwala"
VERIFY_SHORTENER_PROVIDER = environ.get('VERIFY_SHORTENER_PROVIDER', 'shortwala')

# IndiaEarnX credentials (kept here, out of rotation — not part of the current toggle)
INDIAEARNX_URL = environ.get('INDIAEARNX_URL', 'indiaearnx.com')
INDIAEARNX_API = environ.get('INDIAEARNX_API', 'dbf3de7f651ff9c6df2484b353772918a4277635')

# Linkskito credentials
LINKSKITO_URL = environ.get('LINKSKITO_URL', 'linkskito.com')
LINKSKITO_API = environ.get('LINKSKITO_API', '40dd4a4cfbb04cd6cbf66c3d928084375a60e781')

# Shortwala credentials
SHORTWALA_URL = environ.get('SHORTWALA_URL', 'shortwala.com')
SHORTWALA_API = environ.get('SHORTWALA_API', '37b48c29b7a3d4ea1653fc1792e4e7c52c93895e')

# Resolves the active provider into the two vars the rest of the bot actually uses.
# To switch, just change VERIFY_SHORTENER_PROVIDER above to 'linkskito' or 'shortwala'.
if VERIFY_SHORTENER_PROVIDER == 'shortwala':
    VERIFY_SHORTLINK_URL = SHORTWALA_URL
    VERIFY_SHORTLINK_API = SHORTWALA_API
else:
    VERIFY_SHORTLINK_URL = LINKSKITO_URL
    VERIFY_SHORTLINK_API = LINKSKITO_API

VERIFY_TUTORIAL = environ.get('VERIFY_TUTORIAL', 'https://t.me/Godlixhowtoverify')

# If You Fill Second Shortner Then Bot Attach Both First And Second Shortner And Use It For Verify.
VERIFY_SECOND_SHORTNER = bool(environ.get('VERIFY_SECOND_SHORTNER', False))
# if verify second shortner is True then fill below url and api
VERIFY_SND_SHORTLINK_URL = environ.get('VERIFY_SND_SHORTLINK_URL', '')
VERIFY_SND_SHORTLINK_API = environ.get('VERIFY_SND_SHORTLINK_API', '')


# Shortlink Info
SHORTLINK_MODE = bool(environ.get('SHORTLINK_MODE', False)) # Set True Or False
SHORTLINK_URL = environ.get('SHORTLINK_URL', 'https://api-ssl.bitly.com/v4/shorten')
SHORTLINK_API = environ.get('SHORTLINK_API', 'cbdcab311c074d63fee4e94708fcfdea5e6a8193')
TUTORIAL = environ.get('TUTORIAL', 'https://t.me/Goflix_AdminBot') # How Open Shortner Link Video Link , Channel Link Where You Upload Your Video.


# Others
CACHE_TIME = int(environ.get('CACHE_TIME', 1800))
MAX_B_TN = environ.get("MAX_B_TN", "5")
PORT = environ.get("PORT", "8080")
MSG_ALRT = environ.get('MSG_ALRT', 'Goflix Team  ❤️')
CUSTOM_FILE_CAPTION = environ.get("CUSTOM_FILE_CAPTION", f"{script.CAPTION}")
BATCH_FILE_CAPTION = environ.get("BATCH_FILE_CAPTION", CUSTOM_FILE_CAPTION)
IMDB_TEMPLATE = environ.get("IMDB_TEMPLATE", f"{script.IMDB_TEMPLATE_TXT}")
MAX_LIST_ELM = environ.get("MAX_LIST_ELM", None)


# Choose Option Settings 
LANGUAGES = ["malayalam", "mal", "tamil", "tam" ,"english", "eng", "hindi", "hin", "telugu", "tel", "kannada", "kan"]
SEASONS = ["season 1", "season 2", "season 3", "season 4", "season 5", "season 6", "season 7", "season 8", "season 9", "season 10"]
EPISODES = ["E01", "E02", "E03", "E04", "E05", "E06", "E07", "E08", "E09", "E10", "E11", "E12", "E13", "E14", "E15", "E16", "E17", "E18", "E19", "E20", "E21", "E22", "E23", "E24", "E25", "E26", "E27", "E28", "E29", "E30", "E31", "E32", "E33", "E34", "E35", "E36", "E37", "E38", "E39", "E40"]
QUALITIES = ["360p", "480p", "720p", "1080p", "1440p", "2160p"]
YEARS = ["1900", "1991", "1992", "1993", "1994", "1995", "1996", "1997", "1998", "1999", "2000", "2001", "2002", "2003", "2004", "2005", "2006", "2007", "2008", "2009", "2010", "2011", "2012", "2013", "2014", "2015", "2016", "2017", "2018", "2019", "2020", "2021", "2022", "2023", "2024", "2025"]


                           


# Online Stream and Download
STREAM_MODE = bool(environ.get('STREAM_MODE', True)) # Set True or False

# If Stream Mode Is True Then Fill All Required Variable, If False Then Don't Fill.
MULTI_CLIENT = False
SLEEP_THRESHOLD = int(environ.get('SLEEP_THRESHOLD', '60'))
PING_INTERVAL = int(environ.get("PING_INTERVAL", "1200"))  # 20 minutes
if 'DYNO' in environ:
    ON_HEROKU = True
else:
    ON_HEROKU = False
URL = environ.get("URL", "https://powerful-jacklin-goflixstream-source-83f43a0d.koyeb.app")


# Rename Info : If True Then Bot Rename File Else Not
RENAME_MODE = bool(environ.get('RENAME_MODE', False)) # Set True or False


# Auto Approve Info : If True Then Bot Approve New Upcoming Join Request Else Not
AUTO_APPROVE_MODE = bool(environ.get('AUTO_APPROVE_MODE', True)) # Set True or False


# Start Command Reactions
REACTIONS = ["🤝", "😇", "🤗", "😍", "👍", "🎅", "😐", "🥰", "🤩", "😱", "🤣", "😘", "👏", "😛", "😈", "🎉", "⚡️", "🫡", "🤓", "😎", "🏆", "🔥", "🤭", "🌚", "🆒", "👻", "😁"] #don't add any emoji because tg not support all emoji reactions


if MULTIPLE_DATABASE == False:
    USER_DB_URI = DATABASE_URI
    OTHER_DB_URI = DATABASE_URI
    FILE_DB_URI = DATABASE_URI
    SEC_FILE_DB_URI = DATABASE_URI
else:
    USER_DB_URI = DATABASE_URI    # This Db is for User Data Store
    OTHER_DB_URI = O_DB_URI       # This Db Is For Other Data Store
    FILE_DB_URI = F_DB_URI        # This Db Is For File Data Store
    SEC_FILE_DB_URI = S_DB_URI    # This Db is for File Data Store When First Db Is Going To Be Full.

# Where premium / payment data lives. Empty PREMIUM_DB_URI = same DB as users (old behaviour).
PREMIUM_DB_URI = P_DB_URI or USER_DB_URI
