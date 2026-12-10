"""/own_shortener - the easy switch for the Goflix OWN verification shortener (own_shortener.py).

    /own_shortener auto     outside shortener first; when it does not work, the Goflix pages are used
    /own_shortener on       always use the Goflix pages
    /own_shortener off      never use the Goflix pages (old behaviour)
    /own_shortener status   current mode, outside shortener health, timers, ad slots
    /own_shortener check    test the outside shortener right now
    /own_shortener test     send yourself a test link to look at the pages
"""
from pyrogram import Client, filters, enums
from pyrogram.types import InlineKeyboardMarkup, InlineKeyboardButton

from info import ADMINS
from utils import temp
import own_shortener

_MODE_TEXT = {
    "auto": "🟢 <b>AUTO</b> - outside shortener first, Goflix pages when it fails",
    "on": "🟣 <b>ON</b> - always the Goflix pages",
    "off": "⚪ <b>OFF</b> - never the Goflix pages (old behaviour)",
}


def _mins(seconds):
    return f"{seconds} sec" if seconds < 120 else f"{seconds // 60} min"


async def _status_text():
    mode = await own_shortener.get_mode()
    slots = own_shortener.ad_slots_status()
    filled = [k for k, v in slots.items() if v]
    empty = [k for k, v in slots.items() if not v and k != "head"]
    return (
        "🔗 <b>Goflix own shortener</b>\n\n"
        f"Mode: {_MODE_TEXT[mode]}\n"
        f"Outside shortener: <b>{own_shortener.external_status_text()}</b>\n"
        f"Page 2 wait: <b>{_mins(own_shortener.WAIT_P2)}</b> | Page 3 wait: <b>{_mins(own_shortener.WAIT_P3)}</b>\n"
        f"Link works for: <b>{own_shortener.LINK_TTL // 3600} h</b>\n"
        f"Ad slots with your ad: <b>{', '.join(filled) or 'none'}</b>\n"
        f"Empty ad slots: <b>{', '.join(empty) or 'none'}</b>\n\n"
        "<code>/own_shortener auto</code> | <code>on</code> | <code>off</code> | <code>check</code> | <code>test</code>"
    )


@Client.on_message(filters.command("own_shortener") & filters.private)
async def own_shortener_cmd(client, message):
    if not message.from_user or message.from_user.id not in ADMINS:
        return await message.reply_text("⛔ This command is for the bot owner/admins only.")
    arg = (message.command[1].lower() if len(message.command) > 1 else "status")
    try:
        if arg in ("on", "off", "auto"):
            await own_shortener.set_mode(arg)
            return await message.reply_text(
                "✅ Saved.\n\n" + await _status_text(), parse_mode=enums.ParseMode.HTML)
        if arg == "check":
            ok, ms, note, url = await own_shortener.check_external_now()
            verdict = "✅ fast" if ok else "⚠️ SLOW or DOWN"
            return await message.reply_text(
                f"🔎 <b>Outside shortener test</b>\n{url or '-'}\n\n{verdict} - answered <b>{note}</b> in <b>{ms} ms</b> "
                f"(slow means more than {own_shortener.SLOW_SECONDS} s)\n\n" + await _status_text(),
                parse_mode=enums.ParseMode.HTML, disable_web_page_preview=True)
        if arg == "test":
            link = own_shortener.make_own_link(f"https://t.me/{temp.U_NAME}")
            return await message.reply_text(
                "🧪 <b>Test link</b> - go through the 3 pages (it ends on this bot, nothing is verified).",
                parse_mode=enums.ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Open test pages", url=link)]]),
            )
        return await message.reply_text(await _status_text(), parse_mode=enums.ParseMode.HTML)
    except Exception as e:
        return await message.reply_text(f"❌ Failed: <code>{e}</code>", parse_mode=enums.ParseMode.HTML)
