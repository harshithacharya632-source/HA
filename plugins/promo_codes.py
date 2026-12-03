# plugins/promo_codes.py
# ---------------------------------------------------------------------
#  ADMIN (private chat)
#   /gen_promo 7day                 1 code, 1 use
#   /gen_promo 7day 50              1 shared code, 50 people can use it
#   /gen_promo 1month count=10      10 single-use codes at once
#     options: uses=N  valid=3day|never  count=N  code=DIWALI50  for=USER_ID  note=text
#   /promo_list      all codes + stats        /promo_info CODE   who used it
#   /promo_revoke CODE                        (buttons: revoke, make another, clean up)
#
#  USERS
#   /redeem CODE     (also /promo CODE)
#   t.me/<bot>?start=promo_CODE     one-tap link, the admin gets it with every new code
#
#  Premium from a code is ADDED on top of whatever premium the user still has.
#  Database part: database/promo_db.py      Helpers: promo_utils.py
# ---------------------------------------------------------------------
import datetime
import logging
import time

from pymongo.errors import DuplicateKeyError
from pyrogram import Client, filters, enums
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from database.users_chats_db import db, _COLLECTION_SPECS
from database.promo_db import PromoStore
from info import PREMIUM_AND_REFERAL_MODE, LOG_CHANNEL, ADMINS
from premium_share import fmt_remaining, fmt_expiry, h, mention, normalize_code
from promo_utils import (
    parse_duration, normalize_promo, valid_custom_code, status_of, STATUS_LABEL,
    MIN_SECONDS, MAX_SECONDS, MAX_USES, MAX_BULK, DEFAULT_VALID_DAYS,
)

logger = logging.getLogger(__name__)
HTML = enums.ParseMode.HTML
S = enums.ButtonStyle

# Pyrogram runs only the FIRST matching handler of a group, and plugins/pm_filter.py has a
# catch-all private-text handler in group 0 that loads before this file -> commands and buttons
# live in an earlier group (same reason as plugins/premium_login.py).
CMD_GROUP = -4

FAIL_LIMIT = 5               # wrong codes allowed ...
FAIL_WINDOW = 600            # ... per 10 minutes, then a short block
LIST_LINES = 20              # codes shown in /promo_list

store = PromoStore(db, specs=_COLLECTION_SPECS)
_FAILS = {}                  # user_id -> [monotonic times of wrong codes]


# ── small helpers ────────────────────────────────────────────────────────
def _btn(text, data, style=None):
    return InlineKeyboardButton(text, callback_data=data, style=style) if style else InlineKeyboardButton(text, callback_data=data)


def _is_banned(uid):
    try:
        from utils import temp
        return uid in (getattr(temp, "BANNED_USERS", None) or [])
    except Exception:
        return False


def _is_admin(uid):
    return uid in ADMINS


def _full_name(u):
    return " ".join(x for x in (getattr(u, "first_name", None), getattr(u, "last_name", None)) if x) or "User"


def _dur(seconds):
    return fmt_remaining(datetime.timedelta(seconds=int(seconds)))


def _bot_username(client):
    u = getattr(getattr(client, "me", None), "username", None)
    if u:
        return u
    try:
        from utils import temp
        return temp.U_NAME
    except Exception:
        return None


def _link(client, code):
    u = _bot_username(client)
    return f"https://t.me/{u}?start=promo_{code}" if u else None


async def _safe_send(client, chat_id, text, markup=None):
    try:
        return await client.send_message(chat_id, text, parse_mode=HTML, reply_markup=markup,
                                         disable_web_page_preview=True)
    except Exception as e:
        logger.info(f"[promo] could not message {chat_id}: {e}")
        return None


async def _safe_edit(message, text, markup=None):
    try:
        await message.edit_text(text, parse_mode=HTML, reply_markup=markup, disable_web_page_preview=True)
    except Exception as e:
        if "MESSAGE_NOT_MODIFIED" not in str(e).upper():
            logger.info(f"[promo] edit failed: {e}")


def _blocked_seconds(uid):
    now = time.monotonic()
    fails = [t for t in _FAILS.get(uid, []) if now - t < FAIL_WINDOW]
    _FAILS[uid] = fails
    if len(fails) >= FAIL_LIMIT:
        return int(FAIL_WINDOW - (now - fails[0])) + 1
    return 0


# =====================================================================
#  ADMIN  -  /gen_promo
# =====================================================================
GEN_USAGE = (
    "🎟 <b>Promo code generator</b>\n\n"
    "<code>/gen_promo 7day</code> - 1 code, 1 use\n"
    "<code>/gen_promo 7day 50</code> - 1 code, 50 people can use it\n"
    "<code>/gen_promo 1month count=10</code> - 10 single-use codes\n"
    "<code>/gen_promo 3day code=DIWALI50 uses=100</code> - your own name\n"
    "<code>/gen_promo 1year for=467833728</code> - only that user\n\n"
    "<b>Options</b>\n"
    "• <code>uses=N</code> people per code (1-%d, default 1)\n"
    "• <code>valid=3day</code> code stops working after this (default %dday, <code>never</code> = no limit)\n"
    "• <code>count=N</code> make N codes (max %d)\n"
    "• <code>code=NAME</code> your own code (4-24 letters/digits)\n"
    "• <code>for=ID</code> only this user can use it\n"
    "• <code>note=text</code> private note (put it last)\n\n"
    "Time units: min, hour, day, week, month, year" % (MAX_USES, DEFAULT_VALID_DAYS, MAX_BULK)
)


def _parse_gen_args(args):
    """-> (options, None) or (None, error text)."""
    seconds = parse_duration(args[0])
    if seconds < MIN_SECONDS:
        return None, "❌ Invalid time. Use for example <code>7day</code>, <code>12hour</code>, <code>1month</code>."
    if seconds > MAX_SECONDS:
        return None, "❌ That is too long (max 10 years)."
    o = {"seconds": seconds, "uses": 1, "valid": DEFAULT_VALID_DAYS * 86400, "count": 1,
         "code": None, "for_user": None, "note": ""}
    i = 1
    while i < len(args):
        tok = args[i]
        i += 1
        if tok.isdigit():                                   # /gen_promo 7day 50
            o["uses"] = int(tok)
            continue
        if "=" not in tok:
            return None, f"❌ I don't understand <code>{h(tok)}</code>.\n\nSend /gen_promo to see how it works."
        key, _, val = tok.partition("=")
        key, val = key.lower(), val.strip()
        if key == "note":
            o["note"] = " ".join([val] + list(args[i:])).strip()[:200]
            break
        if key in ("uses", "use", "max"):
            if not val.isdigit():
                return None, "❌ <code>uses</code> must be a number."
            o["uses"] = int(val)
        elif key in ("count", "n", "qty"):
            if not val.isdigit():
                return None, "❌ <code>count</code> must be a number."
            o["count"] = int(val)
        elif key in ("valid", "exp", "expiry", "ttl"):
            if val.lower() in ("never", "none", "0", "forever"):
                o["valid"] = None
            else:
                v = parse_duration(val)
                if v < MIN_SECONDS or v > MAX_SECONDS:
                    return None, "❌ <code>valid</code> must look like <code>3day</code> or <code>never</code>."
                o["valid"] = v
        elif key in ("code", "name"):
            c = valid_custom_code(val)
            if not c:
                return None, "❌ Code names use 4-24 letters, digits, <code>-</code> or <code>_</code>."
            if normalize_code(c):
                return None, "❌ That name looks like a /login code. Pick another."
            o["code"] = c
        elif key in ("for", "user"):
            if not val.isdigit():
                return None, "❌ <code>for</code> must be a user id."
            o["for_user"] = int(val)
        else:
            return None, f"❌ Unknown option <code>{h(key)}</code>.\n\nSend /gen_promo to see them."
    if not 1 <= o["uses"] <= MAX_USES:
        return None, f"❌ <code>uses</code> must be 1-{MAX_USES}."
    if not 1 <= o["count"] <= MAX_BULK:
        return None, f"❌ <code>count</code> must be 1-{MAX_BULK}."
    if o["code"] and o["count"] > 1:
        return None, "❌ Your own code name works with a single code only (count=1)."
    if o["for_user"]:
        o["uses"] = 1                                       # a code for one person is single use
    return o, None


def _summary(o_or_doc, valid_seconds, uses):
    parts = [f"⏳ {_dur(o_or_doc)} premium", f"👥 {uses} use{'s' if uses != 1 else ''}",
             f"⌛ valid {_dur(valid_seconds)}" if valid_seconds else "⌛ no expiry"]
    return " · ".join(parts)


async def _create_and_show(client, message, o, admin_id):
    """Create the codes and show them (used by /gen_promo and by the 'make another' button)."""
    codes = []
    try:
        for _ in range(o["count"]):
            codes.append(await store.create(
                seconds=o["seconds"], max_uses=o["uses"], valid_seconds=o["valid"], created_by=admin_id,
                for_user=o["for_user"], note=o["note"], code=o["code"]))
    except DuplicateKeyError:
        return await message.reply_text("❌ That code name already exists. Pick another (see /promo_list).")
    except Exception as e:
        logger.exception(f"[promo] create failed: {e}")
        return await message.reply_text(
            "❌ <b>Could not create the code.</b>\n\nThe database refused the write (storage full?). "
            "Send /dbcheck.\n\n" f"<code>{h(str(e)[:150])}</code>", parse_mode=HTML)

    summ = _summary(o["seconds"], o["valid"], o["uses"])
    extra = f"\n👤 Only for <code>{o['for_user']}</code>" if o["for_user"] else ""
    note = f"\n📝 {h(o['note'])}" if o["note"] else ""
    if len(codes) == 1:
        c = codes[0]["code"]
        link = _link(client, c)
        text = (f"🎟 <b>Promo code ready</b>\n\n<code>{c}</code>  (tap to copy)\n\n{summ}{extra}{note}\n\n"
                + (f"🔗 One-tap link:\n{link}\n\n" if link else "")
                + f"Users send: <code>/redeem {c}</code>")
        kb = InlineKeyboardMarkup([
            [_btn("📋 Info", f"promo_info#{c}", S.PRIMARY), _btn("🗑 Revoke", f"promo_rev#{c}", S.DANGER)],
            [_btn("➕ Make another like this", f"promo_dup#{c}", S.SUCCESS)]])
    else:
        lines = "\n".join(f"<code>{d['code']}</code>" for d in codes)
        text = f"🎟 <b>{len(codes)} promo codes ready</b>\n\n{lines}\n\n{summ}{extra}{note}\n\nUsers send: <code>/redeem CODE</code>"
        kb = InlineKeyboardMarkup([[_btn("📜 All codes", "promo_list", S.PRIMARY)]])
    await message.reply_text(text, parse_mode=HTML, reply_markup=kb, disable_web_page_preview=True)


@Client.on_message(filters.command(["gen_promo", "genpromo", "promo_gen"]), group=CMD_GROUP)
async def gen_promo_cmd(client, message):
    if PREMIUM_AND_REFERAL_MODE == False or not message.from_user:
        return
    if not _is_admin(message.from_user.id):
        return
    if message.chat.type != enums.ChatType.PRIVATE:
        return await message.reply_text("🔒 Use /gen_promo in my private chat so the codes stay secret.")
    args = list(message.command[1:])
    if not args:
        return await message.reply_text(GEN_USAGE, parse_mode=HTML)
    o, err = _parse_gen_args(args)
    if err:
        return await message.reply_text(err, parse_mode=HTML)
    await _create_and_show(client, message, o, message.from_user.id)


# =====================================================================
#  ADMIN  -  list / info / revoke
# =====================================================================
def _line(d):
    used = int(d["max_uses"]) - int(d["uses_left"])
    exp = f" · ⌛ {d['expires_at'].strftime('%d/%m')}" if d.get("expires_at") else ""
    who = f" · 👤 {d['for_user']}" if d.get("for_user") else ""
    return f"<code>{d['code']}</code> · {_dur(d['seconds'])} · {used}/{d['max_uses']}{exp}{who}"


async def _list_panel():
    now = datetime.datetime.now()
    docs = await store.all_codes()
    by = {"active": [], "used_up": [], "expired": [], "revoked": []}
    redeems = given = 0
    for d in docs:
        by[status_of(d, now)].append(d)
        n = len(d.get("redeemed") or [])
        redeems += n
        given += n * int(d["seconds"])
    t = ["🎟 <b>Promo codes</b>\n",
         f"✅ Active: <b>{len(by['active'])}</b>   🔥 Used up: {len(by['used_up'])}\n"
         f"⌛ Expired: {len(by['expired'])}   🚫 Revoked: {len(by['revoked'])}",
         f"🙋 Redeemed in total: <b>{redeems}</b>   ⏳ Given: <b>{_dur(given) if given else '0m'}</b>\n"]
    if by["active"]:
        t.append("<b>Active codes</b> (used/total)")
        t.extend(_line(d) for d in by["active"][:LIST_LINES])
        if len(by["active"]) > LIST_LINES:
            t.append(f"… and {len(by['active']) - LIST_LINES} more")
        t.append("\nDetails / revoke: <code>/promo_info CODE</code>")
    else:
        t.append("No active codes. Make one: <code>/gen_promo 7day</code>")
    done = len(by["used_up"]) + len(by["expired"]) + len(by["revoked"])
    kb = [[_btn("🔃 Refresh", "promo_list", S.PRIMARY)]]
    if done:
        kb[0].append(_btn(f"🧹 Clean {done}", "promo_clean", S.DANGER))
    kb.append([_btn("✖ Close", "promo_close")])
    return "\n".join(t), InlineKeyboardMarkup(kb)


async def _info_panel(doc):
    now = datetime.datetime.now()
    st = status_of(doc, now)
    used = int(doc["max_uses"]) - int(doc["uses_left"])
    t = [f"🎟 <b>Promo code</b>  {STATUS_LABEL[st]}\n",
         f"<code>{doc['code']}</code>",
         f"⏳ Gives: <b>{_dur(doc['seconds'])}</b> premium",
         f"👥 Used: <b>{used}/{doc['max_uses']}</b>",
         f"⌛ Valid until: {fmt_expiry(doc['expires_at']) if doc.get('expires_at') else 'no expiry'}"]
    if doc.get("for_user"):
        t.append(f"👤 Only for: <code>{doc['for_user']}</code>")
    if doc.get("note"):
        t.append(f"📝 {h(doc['note'])}")
    t.append(f"🛠 Created: {fmt_expiry(doc['created_at'])} by <code>{doc['created_by']}</code>")
    red = doc.get("redeemed") or []
    if red:
        t.append(f"\n<b>Redeemed by</b> (last {min(10, len(red))})")
        for r in red[-10:][::-1]:
            uname = f" @{h(r['username'])}" if r.get("username") else ""
            t.append(f"• {mention(r['id'], r.get('name') or 'User')}{uname} <code>{r['id']}</code> · {r['at'].strftime('%d/%m %H:%M')}")
    else:
        t.append("\nNobody has used it yet.")
    kb = []
    if st == "active":
        kb.append([_btn("🗑 Revoke", f"promo_rev#{doc['code']}", S.DANGER),
                   _btn("➕ Make another", f"promo_dup#{doc['code']}", S.SUCCESS)])
    kb.append([_btn("🔃 Refresh", f"promo_info#{doc['code']}", S.PRIMARY), _btn("📜 All", "promo_list"),
               _btn("✖ Close", "promo_close")])
    return "\n".join(t), InlineKeyboardMarkup(kb)


@Client.on_message(filters.command(["promo_list", "promos", "promolist"]), group=CMD_GROUP)
async def promo_list_cmd(client, message):
    if PREMIUM_AND_REFERAL_MODE == False or not message.from_user or not _is_admin(message.from_user.id):
        return
    if message.chat.type != enums.ChatType.PRIVATE:
        return await message.reply_text("🔒 Use /promo_list in my private chat.")
    try:
        text, kb = await _list_panel()
    except Exception as e:
        logger.exception(f"[promo] list failed: {e}")
        return await message.reply_text("⚠️ Could not read the codes right now. Try again in a minute.")
    await message.reply_text(text, parse_mode=HTML, reply_markup=kb, disable_web_page_preview=True)


@Client.on_message(filters.command(["promo_info", "promoinfo"]), group=CMD_GROUP)
async def promo_info_cmd(client, message):
    if PREMIUM_AND_REFERAL_MODE == False or not message.from_user or not _is_admin(message.from_user.id):
        return
    if message.chat.type != enums.ChatType.PRIVATE:
        return await message.reply_text("🔒 Use /promo_info in my private chat.")
    code = normalize_promo("".join(message.command[1:]))
    if not code:
        return await message.reply_text("Usage: <code>/promo_info GFP-ABCD-EFGH</code>", parse_mode=HTML)
    doc = await store.get(code)
    if not doc:
        return await message.reply_text("❌ No such code. See /promo_list")
    text, kb = await _info_panel(doc)
    await message.reply_text(text, parse_mode=HTML, reply_markup=kb, disable_web_page_preview=True)


@Client.on_message(filters.command(["promo_revoke", "revoke_promo"]), group=CMD_GROUP)
async def promo_revoke_cmd(client, message):
    if PREMIUM_AND_REFERAL_MODE == False or not message.from_user or not _is_admin(message.from_user.id):
        return
    code = normalize_promo("".join(message.command[1:]))
    if not code:
        return await message.reply_text("Usage: <code>/promo_revoke GFP-ABCD-EFGH</code>", parse_mode=HTML)
    if await store.revoke(code):
        return await message.reply_text(f"🚫 Revoked <code>{code}</code>. Nobody can use it any more.", parse_mode=HTML)
    await message.reply_text("❌ No active code with that name (already revoked or never existed).")


# =====================================================================
#  USERS  -  /redeem  and  t.me/<bot>?start=promo_CODE
# =====================================================================
async def _do_redeem(client, message, raw):
    uid = message.from_user.id
    wait = _blocked_seconds(uid)
    if wait:
        return await message.reply_text(f"🚫 Too many wrong codes. Try again in {max(1, wait // 60)} min.")
    code = normalize_promo(raw)
    if not code:
        return await message.reply_text("🤔 That doesn't look like a promo code.\n\nSend it like this:\n"
                                        "<code>/redeem GFP-ABCD-EFGH</code>", parse_mode=HTML)
    u = message.from_user
    try:
        status, info = await store.redeem(code, uid, _full_name(u), u.username)
    except Exception as e:
        logger.exception(f"[promo] redeem failed for {uid}: {e}")
        return await message.reply_text("⚠️ Promo codes are temporarily unavailable. Please try again in a minute.")

    if status == "invalid":
        _FAILS.setdefault(uid, []).append(time.monotonic())
        left = max(0, FAIL_LIMIT - len(_FAILS[uid]))
        return await message.reply_text(f"❌ Wrong or revoked code. Check it and try again. ({left} tries left)")
    texts = {
        "expired": "⌛ This promo code has expired.",
        "not_for_you": "🔒 This promo code was made for a different account.",
        "already": "✅ You have already used this promo code.",
        "used_up": "🔥 Sorry, this promo code has been used up.",
        "error": "⚠️ Could not add the premium right now. Your code was NOT used - please try again in a minute.",
    }
    if status != "ok":
        return await message.reply_text(texts.get(status, "⚠️ Could not redeem this code."))

    doc = info["doc"]
    await message.reply_text(
        "🎉 <b>Promo code applied!</b>\n\n"
        f"🎟 <code>{doc['code']}</code>\n"
        f"⏳ Added: <b>{_dur(info['seconds'])}</b>\n"
        f"📅 Your premium ends: <b>{fmt_expiry(info['new_expiry'])}</b>\n\n"
        "Enjoy! 🍿  Check /myplan", parse_mode=HTML)
    left = int(doc["uses_left"])
    if LOG_CHANNEL:
        await _safe_send(client, LOG_CHANNEL,
                         f"🎟 <b>Promo redeemed</b>\n{mention(uid, _full_name(u))} (<code>{uid}</code>)\n"
                         f"<code>{doc['code']}</code> · +{_dur(info['seconds'])} · {left} use(s) left")
    if left <= 0 and doc.get("created_by"):
        await _safe_send(client, int(doc["created_by"]),
                         f"🔥 Your promo code <code>{doc['code']}</code> is now fully used "
                         f"({doc['max_uses']}/{doc['max_uses']}).")


@Client.on_message(filters.command(["redeem", "promo"]), group=CMD_GROUP)
async def redeem_cmd(client, message):
    if PREMIUM_AND_REFERAL_MODE == False:
        return
    if not message.from_user or _is_banned(message.from_user.id):
        return
    if message.chat.type != enums.ChatType.PRIVATE:
        return await message.reply_text("🔒 Please redeem your code in my private chat.")
    if len(message.command) < 2:
        return await message.reply_text("🎟 <b>Have a promo code?</b>\n\nSend it like this:\n"
                                        "<code>/redeem GFP-ABCD-EFGH</code>", parse_mode=HTML)
    await _do_redeem(client, message, "".join(message.command[1:]))


async def _promo_start_filter(_, __, message):
    return bool(message.text and message.from_user and message.chat.type == enums.ChatType.PRIVATE
                and message.command and len(message.command) > 1
                and message.command[1].lower().startswith("promo_"))


@Client.on_message(filters.command("start") & filters.create(_promo_start_filter), group=CMD_GROUP)
async def promo_start_link(client, message):
    """t.me/<bot>?start=promo_CODE  - redeems the code, then lets the person /start normally."""
    if PREMIUM_AND_REFERAL_MODE == False or _is_banned(message.from_user.id):
        return
    await _do_redeem(client, message, message.command[1][6:])
    await message.reply_text("👉 Send /start to open the bot.")
    message.stop_propagation()                               # only for promo links: normal /start is untouched


# =====================================================================
#  ADMIN  -  buttons
# =====================================================================
@Client.on_callback_query(filters.regex(r"^promo_"), group=CMD_GROUP)
async def promo_cb(client, query):
    try:
        await _promo_cb(client, query)
    except Exception as e:
        logger.exception(f"[promo] callback failed: {e}")
        try:
            await query.answer("⚠️ Something went wrong. Try again.", show_alert=True)
        except Exception:
            pass
    query.stop_propagation()


async def _promo_cb(client, query):
    uid = query.from_user.id
    if not _is_admin(uid):
        return await query.answer("Admins only.", show_alert=True)
    data = query.data
    action, _, code = data.partition("#")

    if action == "promo_close":
        await query.answer()
        return await query.message.delete()

    if action == "promo_list":
        await query.answer()
        text, kb = await _list_panel()
        return await _safe_edit(query.message, text, kb)

    if action == "promo_clean":
        n = await store.clean()
        await query.answer(f"Removed {n} old code(s)")
        text, kb = await _list_panel()
        return await _safe_edit(query.message, text, kb)

    doc = await store.get(code) if code else None
    if not doc:
        return await query.answer("That code no longer exists.", show_alert=True)

    if action == "promo_info":
        await query.answer()
        text, kb = await _info_panel(doc)
        return await _safe_edit(query.message, text, kb)

    if action == "promo_rev":
        ok = await store.revoke(code)
        await query.answer("Revoked" if ok else "Already revoked")
        text, kb = await _info_panel(await store.get(code))
        return await _safe_edit(query.message, text, kb)

    if action == "promo_dup":
        await query.answer("Making a new code…")
        o = {"seconds": int(doc["seconds"]), "uses": int(doc["max_uses"]), "valid": doc.get("valid_seconds"),
             "count": 1, "code": None, "for_user": None, "note": doc.get("note") or ""}
        return await _create_and_show(client, query.message, o, uid)

    await query.answer()
