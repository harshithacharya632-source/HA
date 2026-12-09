"""Manage the ads on the Goflix OWN shortener pages (own_shortener.py) straight from the bot.

Admins only, in private chat:

    /ads_p21   Page 2 - top banner
    /ads_p22   Page 2 - bottom banner
    /ads_p31   Page 3 - left column
    /ads_p32   Page 3 - right column
    /ads_p33   Page 3 - bottom banner
    /ads_head  a <script> for the page <head> (raw code only)

How to fill a slot (examples for /ads_p21):

    1. Send a PHOTO with the caption   /ads_p21 https://where-it-opens.com
       (or reply to a photo you already sent with   /ads_p21 https://where-it-opens.com)
       The link is optional - without it the banner is just a picture.
    2. /ads_p21 https://site.com/banner.jpg https://where-it-opens.com
       (first link = image, second link = where a tap opens)
    3. /ads_p21 <a href="..."><img src="..."></a>
       Anything that starts with "<" is used as raw HTML (ad network code).

    /ads              show what is in every slot
    /ads_clear p21    empty one slot  (/ads_clear all = every slot)

Saved in MongoDB, live in about 20 seconds, no redeploy needed.
"""
import html
from urllib.parse import urlparse

from pyrogram import Client, filters, enums

from info import ADMINS
import own_shortener

# command suffix -> (slot name in own_shortener.py, label)
SLOTS = {
    "p21": ("p2_top", "Page 2 - top banner"),
    "p22": ("p2_bottom", "Page 2 - bottom banner"),
    "p31": ("p3_left", "Page 3 - left column"),
    "p32": ("p3_right", "Page 3 - right column"),
    "p33": ("p3_bottom", "Page 3 - bottom banner"),
    "head": ("head", "Page <head> script"),
}
_IMG_EXT = (".jpg", ".jpeg", ".png", ".webp", ".gif")
_SET_COMMANDS = [f"ads_{k}" for k in SLOTS]
_HTML = enums.ParseMode.HTML


def _is_admin(message):
    return bool(message.from_user and message.from_user.id in ADMINS)


def _valid_url(u):
    try:
        p = urlparse(u)
    except Exception:
        return False
    return p.scheme in ("http", "https") and bool(p.netloc)


def _looks_like_image(u):
    return urlparse(u).path.lower().endswith(_IMG_EXT)


def _find_media(message):
    """The photo (or image file) sent with the command, or in the message it replies to."""
    for m in (message, message.reply_to_message):
        if not m:
            continue
        if m.photo:
            return m, m.photo.file_id, "image/jpeg", m.photo.file_size or 0
        doc = m.document
        if doc and (doc.mime_type or "") in own_shortener.AD_IMAGE_TYPES:
            return m, doc.file_id, doc.mime_type, doc.file_size or 0
    return None


def _link_html(dest, img_src):
    img = (f'<img src="{html.escape(img_src, quote=True)}" alt="Ad" '
           'style="max-width:100%;height:auto;border-radius:12px;display:block">')
    if not dest:
        return img
    return (f'<a href="{html.escape(dest, quote=True)}" target="_blank" rel="noopener sponsored">'
            f'{img}</a>')


def _usage(cmd, label):
    return (
        f"<b>{html.escape(label)}</b>\n\n"
        f"• Send a <b>photo</b> with the caption <code>/{cmd} https://your-link.com</code>\n"
        f"• or <code>/{cmd} https://site.com/banner.jpg https://your-link.com</code>\n"
        f"• or <code>/{cmd} &lt;ad code&gt;</code>  (raw HTML / ad network code)\n\n"
        f"<code>/ads</code> shows every slot, <code>/ads_clear {cmd.split('_')[1]}</code> empties this one."
    )


@Client.on_message(filters.command(_SET_COMMANDS) & filters.private)
async def ads_set(client, message):
    if not _is_admin(message):
        return await message.reply_text("⛔ This command is for the bot owner/admins only.")
    cmd = message.command[0].lower()
    key = cmd.split("_", 1)[1]
    if key not in SLOTS:
        return
    slot, label = SLOTS[key]

    raw = (message.text or message.caption or "")
    parts = raw.split(None, 1)
    rest = parts[1].strip() if len(parts) > 1 else ""

    try:
        # --- raw HTML (ad network code) ---
        if rest.startswith("<"):
            await own_shortener.set_ad(slot, rest)
            return await message.reply_text(
                f"✅ Saved in <b>{html.escape(label)}</b> (raw code).\nLive in ~20 seconds. "
                "Check it with <code>/own_shortener test</code>.", parse_mode=_HTML)

        if slot == "head":
            return await message.reply_text(
                "The <head> slot takes raw code only, for example:\n"
                "<code>/ads_head &lt;script async src=\"...\"&gt;&lt;/script&gt;</code>", parse_mode=_HTML)

        urls = [t for t in rest.split() if t.lower().startswith(("http://", "https://"))]
        for u in urls:
            if not _valid_url(u):
                return await message.reply_text(f"❌ This is not a valid link: <code>{html.escape(u)}</code>",
                                                parse_mode=_HTML)

        media = _find_media(message)

        # --- a photo sent to the bot (+ optional link where it opens) ---
        if media:
            src_msg, file_id, mime, size = media
            if size and size > own_shortener.MAX_AD_IMAGE_BYTES:
                return await message.reply_text(
                    "❌ That image is too big (max 1.5 MB). Send it as a normal photo, not as a file.")
            buf = await client.download_media(file_id, in_memory=True)
            data = buf.getvalue() if hasattr(buf, "getvalue") else bytes(buf)
            dest = urls[0] if urls else None
            # version number in the address so browsers load the new banner at once
            import time
            img_src = f"/go-ad/{slot}?v={int(time.time())}"
            await own_shortener.set_ad(slot, _link_html(dest, img_src), image=(mime, data))
            return await message.reply_text(
                f"✅ Banner saved in <b>{html.escape(label)}</b>.\n"
                f"Opens: {html.escape(dest) if dest else 'nothing (picture only)'}\n"
                "Live in ~20 seconds. Check it with <code>/own_shortener test</code>.", parse_mode=_HTML)

        # --- image link (+ optional link where it opens) ---
        if len(urls) >= 2:
            img_url, dest = urls[0], urls[1]
        elif len(urls) == 1 and _looks_like_image(urls[0]):
            img_url, dest = urls[0], None
        else:
            return await message.reply_text(_usage(cmd, label), parse_mode=_HTML)

        await own_shortener.set_ad(slot, _link_html(dest, img_url))
        return await message.reply_text(
            f"✅ Banner saved in <b>{html.escape(label)}</b>.\n"
            f"Opens: {html.escape(dest) if dest else 'nothing (picture only)'}\n"
            "Live in ~20 seconds. Check it with <code>/own_shortener test</code>.", parse_mode=_HTML)
    except ValueError as e:
        return await message.reply_text(f"❌ {html.escape(str(e))}")
    except Exception as e:
        return await message.reply_text(f"❌ Failed: <code>{html.escape(str(e))}</code>", parse_mode=_HTML)


@Client.on_message(filters.command("ads") & filters.private)
async def ads_status(client, message):
    if not _is_admin(message):
        return await message.reply_text("⛔ This command is for the bot owner/admins only.")
    await own_shortener.refresh_ads(force=True)
    src = own_shortener.ad_sources()
    names = {"bot": "✅ set with a bot command", "env/file": "✅ from env var / file", None: "⬜ empty"}
    lines = [f"/ads_{k} - {html.escape(label)}: {names[src[slot]]}" for k, (slot, label) in SLOTS.items()]
    await message.reply_text(
        "📢 <b>Goflix shortener ads</b>\n\n" + "\n".join(lines) + "\n\n"
        "Fill a slot: send a photo with the caption <code>/ads_p21 https://your-link.com</code>\n"
        "or <code>/ads_p21 https://site.com/banner.jpg https://your-link.com</code>\n"
        "or <code>/ads_p21 &lt;ad code&gt;</code>\n"
        "Empty a slot: <code>/ads_clear p21</code>  (<code>/ads_clear all</code> = every slot)",
        parse_mode=_HTML, disable_web_page_preview=True)


@Client.on_message(filters.command("ads_clear") & filters.private)
async def ads_clear(client, message):
    if not _is_admin(message):
        return await message.reply_text("⛔ This command is for the bot owner/admins only.")
    arg = (message.command[1].lower().lstrip("/").replace("ads_", "") if len(message.command) > 1 else "")
    if arg == "all":
        keys = list(SLOTS)
    elif arg in SLOTS:
        keys = [arg]
    else:
        return await message.reply_text(
            "Use <code>/ads_clear p21</code> (p21, p22, p31, p32, p33, head) or <code>/ads_clear all</code>.",
            parse_mode=_HTML)
    try:
        for k in keys:
            await own_shortener.clear_ad(SLOTS[k][0])
        await message.reply_text("✅ Emptied: " + ", ".join(SLOTS[k][1] for k in keys) +
                                 "\nA slot with no ad shows the \"Your ad can be here\" box again.")
    except Exception as e:
        await message.reply_text(f"❌ Failed: <code>{html.escape(str(e))}</code>", parse_mode=_HTML)
