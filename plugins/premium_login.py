# plugins/premium_login.py
# ---------------------------------------------------------------------
#  /premium_transfer <user_id> [days]   (also /premium_transper)
#       give premium to a friend / family member: some days (you keep the rest),
#       or - with no days - your FULL remaining premium.
#  /login
#       premium owner : shows the login code, the accounts logged in (x/2) and lets you
#                       generate / revoke a code and log any account out.
#       other account : asks for the code, then logs in to the owner's premium.
#       The owner gets a message with the details of every new login.
#
#  Database part: database/premium_share_db.py        Helpers: premium_share.py
#  Koyeb env vars (optional): MAX_LOGIN_DEVICES=2, LOGIN_CODE_MINUTES=15
# ---------------------------------------------------------------------
import asyncio
import datetime
import logging
import re
import time

from pyrogram import Client, filters, enums
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from database.users_chats_db import db
from utils import temp
from info import PREMIUM_AND_REFERAL_MODE, LOG_CHANNEL
from premium_share import (
    MAX_LOGIN_DEVICES, LOGIN_CODE_MINUTES, normalize_code,
    fmt_remaining, fmt_expiry, h, mention,
)

logger = logging.getLogger(__name__)
HTML = enums.ParseMode.HTML
S = enums.ButtonStyle

# Handler order matters in Pyrogram: in ONE group only the FIRST matching handler runs, and
# pm_filter's pm_text (every private text message, commands included) is loaded BEFORE this
# file - so in group 0 it swallowed /login and /premium_transfer. Own early group = they always
# arrive, whatever folder / order the plugins are loaded in.
CMD_GROUP = -8
AWAIT_SECONDS = 180          # how long /login waits for the code
FAIL_LIMIT = 5               # wrong codes allowed ...
FAIL_WINDOW = 600            # ... per 10 minutes, then a short block

_AWAITING = {}               # user_id -> monotonic deadline (waiting for a code)
_FAILS = {}                  # user_id -> [monotonic times of wrong codes]
_TRANSFER_BUSY = set()       # (sender, target) transfers running right now


def _banned(user):
    return bool(user) and user.id in temp.BANNED_USERS


def _btn(text, data, style=None):
    return InlineKeyboardButton(text, callback_data=data, style=style) if style else InlineKeyboardButton(text, callback_data=data)


def _full_name(u):
    return " ".join(x for x in (getattr(u, "first_name", None), getattr(u, "last_name", None)) if x) or "User"


async def _safe_send(client, chat_id, text, markup=None):
    try:
        return await client.send_message(chat_id, text, parse_mode=HTML, reply_markup=markup,
                                         disable_web_page_preview=True)
    except Exception as e:
        logger.info(f"[premium_login] could not message {chat_id}: {e}")
        return None


async def _safe_edit(message, text, markup=None):
    try:
        await message.edit_text(text, parse_mode=HTML, reply_markup=markup, disable_web_page_preview=True)
    except Exception as e:
        if "MESSAGE_NOT_MODIFIED" not in str(e).upper():
            logger.info(f"[premium_login] edit failed: {e}")


def _blocked_seconds(uid):
    now = time.monotonic()
    fails = [t for t in _FAILS.get(uid, []) if now - t < FAIL_WINDOW]
    _FAILS[uid] = fails
    if len(fails) >= FAIL_LIMIT:
        return int(FAIL_WINDOW - (now - fails[0])) + 1
    return 0


# =====================================================================
#  /premium_transfer
# =====================================================================
TRANSFER_USAGE = (
    "🎁 <b>Premium Transfer</b>\n\n"
    "Share your premium with a friend or family member:\n\n"
    "📦 <b>Some days</b> (you keep the rest):\n"
    "<code>/premium_transfer 467833728 3day</code>\n\n"
    "🎁 <b>Everything</b> (no days):\n"
    "<code>/premium_transfer 467833728</code>\n\n"
    "⚠️ What you send leaves your premium right away."
)
_DAYS_RE = re.compile(r"^(\d{1,4})(?:d|day|days)?$", re.I)


@Client.on_message(filters.private & filters.command(["premium_transfer", "premium_transper"]), group=CMD_GROUP)
async def premium_transfer_cmd(client, message):
    if PREMIUM_AND_REFERAL_MODE == False:
        return
    if not message.from_user or _banned(message.from_user):
        return
    if message.chat.type != enums.ChatType.PRIVATE:
        return await message.reply_text("🔒 Please use /premium_transfer in my private chat.")
    uid = message.from_user.id

    args = list(message.command[1:])
    if args and args[0].lower() == "id":
        args = args[1:]
    if not args or not args[0].isdigit():
        return await message.reply_text(TRANSFER_USAGE, parse_mode=HTML)
    target = int(args[0])

    days = None                                      # no days = the full premium
    rest = "".join(args[1:]).strip()
    if rest:
        m = _DAYS_RE.match(rest)
        if not m or int(m.group(1)) < 1:
            return await message.reply_text(
                "🤔 I didn't understand the days.\n\nSome days: <code>/premium_transfer "
                f"{target} 3day</code>\nEverything: <code>/premium_transfer {target}</code>", parse_mode=HTML)
        days = int(m.group(1))

    if target == uid:
        return await message.reply_text("😅 You can't transfer premium to yourself.")

    exp = await db.own_premium_expiry(uid)
    if not exp:
        if await db.get_login_owner(uid):
            return await message.reply_text(
                "ℹ️ Your premium comes from another account (/login). Only the account that owns "
                "the premium can transfer it.")
        return await message.reply_text("😢 You don't have an active premium to transfer.\n\nCheck /plan")

    remaining = exp - datetime.datetime.now()
    seconds = 0
    if days is not None:
        seconds = days * 86400
        if seconds >= remaining.total_seconds() - 60:
            return await message.reply_text(
                f"⚠️ You only have <b>{fmt_remaining(remaining)}</b> left, so you can't send {days} day(s).\n\n"
                f"Send fewer days, or send everything with no days:\n<code>/premium_transfer {target}</code>",
                parse_mode=HTML)

    try:
        tu = await client.get_users(target)
    except Exception:
        return await message.reply_text(
            "❌ I can't find that user. They must open this bot and press /start once, "
            "then try again.\n\nCheck the id and try again.")
    if getattr(tu, "is_bot", False):
        return await message.reply_text("🤖 You can't transfer premium to a bot.")

    if days is None:
        body = (f"⏳ You transfer your FULL premium: <b>{fmt_remaining(remaining)}</b>\n"
                f"📅 Your expiry: {fmt_expiry(exp)}\n\n"
                "⚠️ You lose your premium immediately (and every account logged in with /login). "
                "This can't be undone.")
    else:
        keep = remaining - datetime.timedelta(seconds=seconds)
        body = (f"📦 You send: <b>{days} day(s)</b>\n"
                f"🔒 You keep: <b>{fmt_remaining(keep)}</b>\n\n"
                f"⚠️ Those {days} day(s) leave your premium right away. This can't be undone.")
    kb = InlineKeyboardMarkup([[
        _btn("✅ Confirm transfer", f"ptx_ok#{uid}#{target}#{int(exp.timestamp())}#{seconds}", S.SUCCESS),
        _btn("❌ Cancel", "ptx_no", S.DANGER),
    ]])
    await message.reply_text(
        "🎁 <b>Premium Transfer</b>\n\n"
        f"👤 To: {mention(target, _full_name(tu))} (<code>{target}</code>)\n"
        f"{body}\n\nConfirm?",
        parse_mode=HTML, reply_markup=kb)


@Client.on_callback_query(filters.regex(r"^ptx_"))
async def premium_transfer_cb(client, query):
    if _banned(query.from_user):
        return await query.answer("You are banned from using this bot.", show_alert=True)
    await _premium_transfer_cb(client, query)
    query.stop_propagation()


async def _premium_transfer_cb(client, query):
    data = query.data
    if data == "ptx_no":
        await query.answer("Cancelled")
        return await _safe_edit(query.message, "❌ Premium transfer cancelled.")
    try:
        parts = data.split("#")
        sender, target, exp_epoch = int(parts[1]), int(parts[2]), int(parts[3])
        seconds = int(parts[4]) if len(parts) > 4 else 0          # 0 = the full premium
    except Exception:
        return await query.answer("Invalid button", show_alert=True)
    uid = query.from_user.id
    if uid != sender:
        return await query.answer("This button is not for you.", show_alert=True)
    key = (sender, target)
    if key in _TRANSFER_BUSY:
        return await query.answer("Already working on it…")
    _TRANSFER_BUSY.add(key)
    try:
        exp = await db.own_premium_expiry(uid)
        if not exp:
            await query.answer()
            return await _safe_edit(query.message, "😢 You don't have an active premium to transfer.")
        if abs(int(exp.timestamp()) - exp_epoch) > 1:
            await query.answer("Your premium changed - start again.", show_alert=True)
            return await _safe_edit(query.message,
                                    "⚠️ Your premium changed since this message. Send /premium_transfer again.")
        await query.answer("Transferring…")
        status, info = await db.transfer_premium(uid, target, seconds or None)
        if status == "too_much":
            return await _safe_edit(query.message, "⚠️ That is more than you have left. Nothing was moved. "
                                                   "Send /premium_transfer again.")
        if status == "changed":
            return await _safe_edit(query.message, "⚠️ Your premium changed while transferring. Nothing was moved. "
                                                   "Send /premium_transfer again.")
        if status == "no_premium":
            return await _safe_edit(query.message, "😢 You don't have an active premium to transfer.")
        if status != "ok":
            return await _safe_edit(query.message, "⚠️ Could not transfer right now. Your premium was NOT changed. "
                                                   "Please try again in a minute.")
        moved = fmt_remaining(info["moved"])
        if info["full"]:
            extra = f"\n🔓 {len(info['devices'])} logged-in account(s) were logged out." if info["devices"] else ""
            await _safe_edit(
                query.message,
                "✅ <b>Premium transferred!</b>\n\n"
                f"👤 To: <code>{target}</code>\n"
                f"⏳ Moved: <b>{moved}</b>{extra}\n\n"
                "You no longer have premium. Get a new one anytime: /plan")
        else:
            await _safe_edit(
                query.message,
                "✅ <b>Premium sent!</b>\n\n"
                f"👤 To: <code>{target}</code>\n"
                f"📦 Sent: <b>{moved}</b>\n"
                f"🔒 You still have: <b>{fmt_remaining(info['sender_left'])}</b>\n"
                f"📅 Your premium ends: {fmt_expiry(info['sender_expiry'])}")
        await _safe_send(
            client, target,
            "🎁 <b>You received a premium gift!</b>\n\n"
            f"{mention(uid, _full_name(query.from_user))} sent you their premium.\n"
            f"⏳ Added: <b>{moved}</b>\n"
            f"📅 Your premium now ends: <b>{fmt_expiry(info['new_expiry'])}</b>\n\n"
            "Enjoy! 🍿  Check /myplan\n"
            "💡 Want to use it on another account too? Send /login")
        for d in info["devices"]:
            await _safe_send(client, int(d["device_id"]),
                             "🔓 The premium account you were logged in to has been transferred, "
                             "so you are logged out.")
        if LOG_CHANNEL:
            await _safe_send(client, LOG_CHANNEL,
                             f"🎁 <b>Premium transfer ({'full' if info['full'] else 'part'})</b>\n"
                             f"{mention(uid, _full_name(query.from_user))} (<code>{uid}</code>) ➜ "
                             f"<code>{target}</code>\n⏳ {moved}")
    finally:
        _TRANSFER_BUSY.discard(key)


# =====================================================================
#  /login  -  panels
# =====================================================================
async def _owner_panel(uid, exp):
    devices = await db.list_devices(uid)
    code = await db.get_login_code(uid)
    full = len(devices) >= MAX_LOGIN_DEVICES
    now = datetime.datetime.now()

    t = ["🔐 <b>Premium Login</b>\n",
         "👑 <b>Your premium</b>",
         f"⏳ Remaining: <b>{fmt_remaining(exp - now)}</b>",
         f"📅 Expires: {fmt_expiry(exp)}\n",
         f"📱 <b>Accounts logged in: {len(devices)}/{MAX_LOGIN_DEVICES}</b>"]
    if devices:
        for i, d in enumerate(devices, 1):
            uname = f" · @{h(d['username'])}" if d.get("username") else ""
            when = fmt_expiry(d["linked_at"]) if d.get("linked_at") else "-"
            t.append(f"{i}. {mention(d['device_id'], d.get('name'))}{uname} · <code>{d['device_id']}</code>\n"
                     f"    🕒 {when}")
    else:
        t.append("None yet.")
    t.append("")
    if code:
        left = max(1, int((code["expires_at"] - now).total_seconds() // 60) + 1)
        t.append("🔑 <b>Login code</b> (tap to copy)\n"
                 f"<code>{code['code']}</code>\n"
                 f"⌛ Valid {left} more min · works for ONE login")
        t.append("\n👉 On the other account: open this bot → <b>/login</b> → send the code.")
    elif full:
        t.append(f"⚠️ Limit reached ({MAX_LOGIN_DEVICES}). Log an account out to add another.")
    else:
        t.append("🔑 No active login code. Tap <b>Generate login code</b>.")

    kb = []
    if code:
        kb.append([_btn("🔄 New code", "plog_new", S.PRIMARY), _btn("🗑 Revoke code", "plog_revoke", S.DANGER)])
    elif not full:
        kb.append([_btn("🔑 Generate login code", "plog_new", S.SUCCESS)])
    for d in devices:
        label = (d.get("name") or str(d["device_id"]))[:18]
        kb.append([_btn(f"🚪 Logout · {label}", f"plog_out#{d['device_id']}", S.DANGER)])
    kb.append([_btn("🔃 Refresh", "plog_refresh", S.PRIMARY), _btn("✖ Close", "plog_close")])
    return "\n".join(t), InlineKeyboardMarkup(kb)


async def _device_panel(client, uid, owner):
    exp = await db.own_premium_expiry(owner)
    try:
        ou = await client.get_users(owner)
        oname = mention(owner, _full_name(ou))
    except Exception:
        oname = f"<code>{owner}</code>"
    t = ["🔐 <b>Premium Login</b>\n", f"✅ This account is logged in to {oname}'s premium."]
    kb = []
    if exp:
        t.append(f"⏳ Remaining: <b>{fmt_remaining(exp - datetime.datetime.now())}</b>")
        t.append(f"📅 Expires: {fmt_expiry(exp)}\n")
        t.append("Premium stays active here as long as that premium is active.")
    else:
        t.append("\n⚠️ That premium has ended, so premium is off here. Get your own: /plan")
    kb.append([_btn("🚪 Logout from this premium", "plog_leave", S.DANGER)])
    kb.append([_btn("🔃 Refresh", "plog_refresh", S.PRIMARY), _btn("✖ Close", "plog_close")])
    return "\n".join(t), InlineKeyboardMarkup(kb)


async def _ask_panel():
    t = ("🔐 <b>Premium Login</b>\n\n"
         "Please send your <b>premium generated code</b> here.\n"
         "It looks like <code>GF-ABCD-EFGH</code>.\n\n"
         "Don't have one? On the account that owns the premium send /login "
         "and tap <b>Generate login code</b>.\n\n"
         f"⏳ Waiting for your code… ({AWAIT_SECONDS // 60} min)")
    kb = InlineKeyboardMarkup([[_btn("❌ Cancel", "plog_cancel", S.DANGER)],
                               [_btn("👑 Buy premium", "buy_premium")]])
    return t, kb


async def _panel_for(client, uid):
    """(text, markup) for whoever `uid` is: owner / logged-in account / has no premium."""
    exp = await db.own_premium_expiry(uid)
    if exp:
        return await _owner_panel(uid, exp)
    owner = await db.get_login_owner(uid, fresh=True)
    if owner:
        return await _device_panel(client, uid, owner)
    _AWAITING[uid] = time.monotonic() + AWAIT_SECONDS
    return await _ask_panel()


@Client.on_message(filters.private & filters.command("login"), group=CMD_GROUP)
async def login_cmd(client, message):
    if PREMIUM_AND_REFERAL_MODE == False:
        return
    if not message.from_user or _banned(message.from_user):
        return
    if message.chat.type != enums.ChatType.PRIVATE:
        return await message.reply_text("🔒 Please use /login in my private chat (the code is secret).")
    uid = message.from_user.id
    if len(message.command) > 1:                       # /login GF-XXXX-XXXX
        return await _try_login(client, message, " ".join(message.command[1:]))
    try:
        text, kb = await _panel_for(client, uid)
    except Exception as e:
        logger.exception(f"[premium_login] panel failed for {uid}: {e}")
        return await message.reply_text("⚠️ Login is temporarily unavailable. Please try again in a minute.")
    await message.reply_text(text, parse_mode=HTML, reply_markup=kb, disable_web_page_preview=True)


# =====================================================================
#  /login  -  sending the code
# =====================================================================
async def _code_filter(_, __, message):
    if PREMIUM_AND_REFERAL_MODE == False or not message.from_user or not message.text:
        return False
    if _banned(message.from_user):
        return False
    if message.chat.type != enums.ChatType.PRIVATE:
        return False
    text = message.text.strip()
    if text.startswith("/"):
        return False
    if normalize_code(text):
        return True                                    # a code pasted on its own
    until = _AWAITING.get(message.from_user.id)
    return bool(until and until > time.monotonic())    # /login asked for it


@Client.on_message(filters.create(_code_filter), group=-3)
async def login_code_message(client, message):
    await _try_login(client, message, message.text)
    message.stop_propagation()


async def _try_login(client, message, raw):
    uid = message.from_user.id
    wait = _blocked_seconds(uid)
    if wait:
        return await message.reply_text(f"🚫 Too many wrong codes. Try again in {max(1, wait // 60)} min.")
    code = normalize_code(raw)
    if not code:
        _AWAITING[uid] = time.monotonic() + AWAIT_SECONDS
        return await message.reply_text("🤔 That doesn't look like a code. It looks like "
                                        "<code>GF-ABCD-EFGH</code> - send it again.", parse_mode=HTML)
    try:
        status, info = await db.redeem_login_code(
            code, uid, _full_name(message.from_user), message.from_user.username, MAX_LOGIN_DEVICES)
    except Exception as e:
        logger.exception(f"[premium_login] redeem failed for {uid}: {e}")
        return await message.reply_text("⚠️ Login is temporarily unavailable. Please try again in a minute.")

    if status == "invalid":
        _FAILS.setdefault(uid, []).append(time.monotonic())
        left = max(0, FAIL_LIMIT - len(_FAILS[uid]))
        _AWAITING[uid] = time.monotonic() + AWAIT_SECONDS
        return await message.reply_text(f"❌ Wrong or revoked code. Check it and send again. ({left} tries left)")
    texts = {
        "expired": "⌛ This code has expired. Ask the owner to generate a new one (/login).",
        "self": "😅 That's your own code - send it from the OTHER account.",
        "has_own": "👑 You already have your own premium, no login needed. Check /myplan",
        "elsewhere": "ℹ️ This account is already logged in to another premium. Send /login and "
                     "tap <b>Logout</b> first.",
        "already": "✅ This account is already logged in to that premium. Check /myplan",
        "owner_inactive": "⚠️ That premium account has ended, so it can't be used to log in.",
        "full": f"🚫 That premium already has {MAX_LOGIN_DEVICES}/{MAX_LOGIN_DEVICES} accounts logged in. "
                "Ask the owner to log one out first.",
    }
    if status != "ok":
        if status in ("self", "has_own", "already", "full", "owner_inactive", "elsewhere", "expired"):
            _AWAITING.pop(uid, None)
        return await message.reply_text(texts.get(status, "⚠️ Login failed."), parse_mode=HTML)

    owner = info["owner_id"]
    _AWAITING.pop(uid, None)
    _FAILS.pop(uid, None)
    ou = None
    try:
        ou = await client.get_users(owner)
        oname = mention(owner, _full_name(ou))
    except Exception:
        oname = f"<code>{owner}</code>"
    shown_note = ""
    try:
        ofirst = getattr(ou, "first_name", None)
        if ofirst:
            if not ((await db.get_user(owner)) or {}).get("name"):
                await db.update_user({"id": owner, "name": ofirst})       # the name shown while logged in
            shown_note = f"\n🪪 While you are logged in, the bot shows <b>{h(ofirst)}</b> as your name."
    except Exception:
        pass
    await message.reply_text(
        "✅ <b>Logged in!</b>\n\n"
        f"You are now using {oname}'s premium.{shown_note}\n"
        f"⏳ Remaining: <b>{fmt_remaining(info['expiry'] - datetime.datetime.now())}</b>\n"
        f"📅 Expires: {fmt_expiry(info['expiry'])}\n\n"
        "Premium stays on while that premium is active.\n"
        "Use /login to see details or to logout.", parse_mode=HTML)

    u = message.from_user
    uname = f" (@{h(u.username)})" if u.username else ""
    await _safe_send(
        client, owner,
        "🔔 <b>New login on your premium</b>\n\n"
        f"👤 {mention(uid, _full_name(u))}{uname}\n"
        f"🆔 <code>{uid}</code>\n"
        f"🕒 {fmt_expiry(datetime.datetime.now())}\n"
        f"📱 Accounts logged in: <b>{info['devices']}/{MAX_LOGIN_DEVICES}</b>\n\n"
        "Not someone you know? Log them out now, then generate a new code.",
        InlineKeyboardMarkup([[_btn("🚪 Logout this account", f"plog_out#{uid}", S.DANGER)],
                              [_btn("📱 Open /login panel", "plog_refresh", S.PRIMARY)]]))


# =====================================================================
#  /login  -  buttons
# =====================================================================
@Client.on_callback_query(filters.regex(r"^plog_"))
async def login_cb(client, query):
    if _banned(query.from_user):
        return await query.answer("You are banned from using this bot.", show_alert=True)
    try:
        await _login_cb(client, query)
    except Exception as e:
        logger.exception(f"[premium_login] callback failed: {e}")
        try:
            await query.answer("⚠️ Something went wrong. Try again.", show_alert=True)
        except Exception:
            pass
    query.stop_propagation()


async def _show_panel(client, query):
    text, kb = await _panel_for(client, query.from_user.id)
    await _safe_edit(query.message, text, kb)


async def _login_cb(client, query):
    uid = query.from_user.id
    data = query.data

    if data == "plog_close":
        await query.answer()
        return await query.message.delete()
    if data == "plog_cancel":
        _AWAITING.pop(uid, None)
        await query.answer("Cancelled")
        return await query.message.delete()
    if data == "plog_refresh":
        await query.answer()
        return await _show_panel(client, query)

    if data == "plog_leave":                           # a logged-in account logs itself out
        doc = await db.unlink_device(uid)
        await query.answer("Logged out" if doc else "You were not logged in")
        await _safe_edit(query.message, "✅ <b>Logged out.</b>\nThis account no longer uses that premium.")
        if doc:
            await _safe_send(client, int(doc["owner_id"]),
                             "🚪 <b>Logged out</b>\n"
                             f"{mention(uid, _full_name(query.from_user))} (<code>{uid}</code>) "
                             "logged out of your premium on their own.")
        return

    # everything below is for the premium OWNER
    exp = await db.own_premium_expiry(uid)
    if not exp:
        return await query.answer("Only an active premium owner can do this.", show_alert=True)

    if data == "plog_new":
        if len(await db.list_devices(uid)) >= MAX_LOGIN_DEVICES:
            return await query.answer(f"Limit reached ({MAX_LOGIN_DEVICES}). Log an account out first.",
                                      show_alert=True)
        await db.create_login_code(uid, LOGIN_CODE_MINUTES)
        await query.answer("New code ready (the old one stopped working)")
        return await _show_panel(client, query)

    if data == "plog_revoke":
        revoked = await db.revoke_login_code(uid)
        await query.answer("Code revoked" if revoked else "There was no active code")
        return await _show_panel(client, query)

    if data.startswith("plog_out#"):
        try:
            device = int(data.split("#", 1)[1])
        except ValueError:
            return await query.answer("Invalid button", show_alert=True)
        doc = await db.unlink_device(device, owner_id=uid)
        await query.answer("Logged out" if doc else "Already logged out")
        await _show_panel(client, query)
        if doc:
            await _safe_send(client, device,
                             "🔓 <b>You were logged out</b> of the premium you logged in to.\n"
                             "Ask the owner for a new code, or get your own: /plan")
        return

    await query.answer()
