# Goflix Maintenance Mode
#
#   /maintenance on [reason]   -> only OWNER + ADMINS can use the bot
#   /maintenance off           -> bot works for everyone again
#   /maintenance               -> show current status
#
# While ON:
#   * normal users  -> "Bot is under maintenance, please wait for some time"
#   * owner/admins  -> bot works normally, plus a "you are a beta tester" notice
#
# Everything here runs at group=-10, before every other handler, so no other
# plugin (search, start, guard, premium...) ever sees a normal user's update.

import html
import time
import asyncio
import logging

from pyrogram import Client, filters, enums
from info import ADMINS, OWNER_ID
from database import maintenance_db as mdb

logger = logging.getLogger(__name__)

# ── Config ────────────────────────────────────────────────────────────────────
USER_REPLY_EVERY = 15        # sec  - max 1 "under maintenance" reply per user
STAFF_NOTICE_EVERY = 1800    # sec  - beta-tester notice for owner/admins every 30 min
GROUP_REPLY_DELETE = 8       # sec  - auto-delete the group reply

_ADMIN_IDS = {a for a in ADMINS if isinstance(a, int)}
if OWNER_ID:
    _ADMIN_IDS.add(OWNER_ID)
_ADMIN_NAMES = {str(a).lstrip("@").lower() for a in ADMINS if isinstance(a, str)}

_last_user_reply = {}
_last_staff_notice = {}


# ── Helpers ───────────────────────────────────────────────────────────────────
def is_staff(user) -> bool:
    if not user:
        return False
    if user.id in _ADMIN_IDS:
        return True
    uname = (getattr(user, "username", None) or "").lower()
    return bool(uname) and uname in _ADMIN_NAMES


def _throttle(store: dict, uid: int, seconds: int) -> bool:
    """True = allowed now. False = still cooling down."""
    now = time.time()
    if now - store.get(uid, 0) < seconds:
        return False
    if len(store) > 5000:
        store.clear()
    store[uid] = now
    return True


def _user_text() -> str:
    reason = mdb.get_state().get("reason")
    text = (
        "🛠 <b>Bot is under maintenance</b>\n\n"
        "We are working on some improvements right now.\n"
        "Please wait for some time and try again. 🙏"
    )
    if reason:
        text += f"\n\n📝 <i>{html.escape(reason)}</i>"
    return text


async def _delete_later(msg, seconds):
    await asyncio.sleep(seconds)
    try:
        await msg.delete()
    except Exception:
        pass


# ── Filters ───────────────────────────────────────────────────────────────────
async def _blocked_check(_, client, update):
    """True when maintenance is ON and the sender is a normal user."""
    user = getattr(update, "from_user", None)
    if user is None:            # channel posts / anonymous admins -> never block (indexing keeps working)
        return False
    if not mdb._loaded:
        await mdb.ensure_loaded()
    if not mdb.is_on():
        return False
    return not is_staff(user)


async def _staff_check(_, client, update):
    """True when maintenance is ON and the sender is owner/admin."""
    user = getattr(update, "from_user", None)
    if not user:
        return False
    if not mdb._loaded:
        await mdb.ensure_loaded()
    return mdb.is_on() and is_staff(user)


async def _is_staff_any(_, client, update):
    return is_staff(getattr(update, "from_user", None))


blocked = filters.create(_blocked_check)
staff_in_maintenance = filters.create(_staff_check)
staff_only = filters.create(_is_staff_any)


# ── 1) Normal users: block everything ────────────────────────────────────────
@Client.on_message(filters.incoming & ~filters.service & blocked, group=-10)
async def maintenance_block_message(client, message):
    uid = message.from_user.id
    try:
        if message.chat.type == enums.ChatType.PRIVATE:
            if _throttle(_last_user_reply, uid, USER_REPLY_EVERY):
                await message.reply(_user_text(), parse_mode=enums.ParseMode.HTML, quote=True)
        else:
            # Groups: only answer commands (plain text = searches, replying to
            # all of them would spam the group). Reply is auto-deleted.
            txt = message.text or message.caption or ""
            if txt.startswith(("/", "!")) and _throttle(_last_user_reply, uid, USER_REPLY_EVERY):
                m = await message.reply(_user_text(), parse_mode=enums.ParseMode.HTML, quote=True)
                asyncio.create_task(_delete_later(m, GROUP_REPLY_DELETE))
    except Exception as e:
        logger.warning(f"maintenance reply failed: {e}")
    message.stop_propagation()


@Client.on_callback_query(blocked, group=-10)
async def maintenance_block_callback(client, query):
    try:
        await query.answer(
            "🛠 Bot is under maintenance.\nPlease wait for some time and try again.",
            show_alert=True,
        )
    except Exception:
        pass
    query.stop_propagation()


@Client.on_inline_query(blocked, group=-10)
async def maintenance_block_inline(client, query):
    try:
        await query.answer(
            results=[],
            cache_time=0,
            switch_pm_text="🛠 Under maintenance - please wait",
            switch_pm_parameter="maintenance",
        )
    except Exception:
        pass
    query.stop_propagation()


# ── 2) Owner/admins: allowed through + beta-tester notice ────────────────────
@Client.on_message(filters.private & filters.incoming & ~filters.service & staff_in_maintenance, group=-9)
async def maintenance_staff_notice(client, message):
    txt = message.text or ""
    if txt.lower().startswith("/maintenance"):
        return                                   # the command already shows the status
    if not _throttle(_last_staff_notice, message.from_user.id, STAFF_NOTICE_EVERY):
        return
    try:
        await message.reply(
            "🧪 <b>Maintenance mode is ON</b>\n\n"
            "You are a <b>beta tester</b> (owner/admin), so the bot works normally for you.\n"
            "Normal users see <i>\"Bot is under maintenance, please wait\"</i>.\n\n"
            "Turn it off with: <code>/maintenance off</code>",
            parse_mode=enums.ParseMode.HTML,
            quote=True,
        )
    except Exception as e:
        logger.warning(f"maintenance staff notice failed: {e}")
    # no stop_propagation -> the admin's real message still goes to the normal handlers


# ── 3) /maintenance on | off | status ────────────────────────────────────────
@Client.on_message(filters.command(["maintenance", "maintain"]) & filters.incoming & staff_only)
async def maintenance_command(client, message):
    parts = (message.text or "").split(None, 2)
    arg = parts[1].lower() if len(parts) > 1 else "status"
    reason = parts[2].strip() if len(parts) > 2 else ""

    if arg in ("on", "enable", "start", "1", "true"):
        await mdb.set_mode(True, reason, by=message.from_user.id)
        _last_staff_notice.clear()
        _last_user_reply.clear()
        await message.reply(
            "🛠 <b>Maintenance mode: ON</b>\n\n"
            "• Normal users: <i>Bot is under maintenance, please wait</i>\n"
            "• Owner/admins (beta testers): bot works normally"
            + (f"\n\n📝 Reason: <i>{html.escape(reason)}</i>" if reason else "")
            + "\n\nTurn off: <code>/maintenance off</code>",
            parse_mode=enums.ParseMode.HTML,
        )

    elif arg in ("off", "disable", "stop", "0", "false"):
        await mdb.set_mode(False, by=message.from_user.id)
        await message.reply(
            "✅ <b>Maintenance mode: OFF</b>\n\nThe bot is working for everyone again.",
            parse_mode=enums.ParseMode.HTML,
        )

    else:
        st = mdb.get_state()
        if not mdb._loaded:
            await mdb.ensure_loaded()
            st = mdb.get_state()
        if st["enabled"]:
            body = "🛠 <b>Maintenance mode: ON</b>"
            if st.get("reason"):
                body += f"\n📝 Reason: <i>{html.escape(st['reason'])}</i>"
        else:
            body = "✅ <b>Maintenance mode: OFF</b>"
        await message.reply(
            body + "\n\nUsage:\n"
            "<code>/maintenance on</code>\n"
            "<code>/maintenance on Back in 30 minutes</code>\n"
            "<code>/maintenance off</code>",
            parse_mode=enums.ParseMode.HTML,
        )
