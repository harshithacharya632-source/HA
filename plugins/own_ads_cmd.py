"""Manage the ads on the Goflix OWN shortener pages (own_shortener.py) straight from the bot.

Admins only, in private chat:

    /ads_p21   Page 2 - top banner
    /ads_p22   Page 2 - bottom banner
    /ads_p30   Page 3 - TOP: a VIDEO (plays on the page) and/or a photo (fallback)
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

    VIDEO (page 3 top):  send a video with the caption   /ads_p30 https://where-it-opens.com
       (or reply to a video you already sent with the same command). It plays on page 3 on its own
       (muted, with a play / sound button). Up to ~10 MB - send a short clip as a normal video.
       If there is no video, or it cannot play, the PHOTO saved with /ads_p30 is shown instead:
       send a photo with the caption  /ads_p30 https://link  exactly like the other slots.
    /ads_clear p30        removes the video AND the photo of that slot
    /ads_clear p30video   removes only the video (the photo stays)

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
    "p30": ("p3_top", "Page 3 - top video / photo"),
    "p31": ("p3_left", "Page 3 - left column"),
    "p32": ("p3_right", "Page 3 - right column"),
    "p33": ("p3_bottom", "Page 3 - bottom banner"),
    "head": ("head", "Page <head> script"),
}
_IMG_EXT = (".jpg", ".jpeg", ".png", ".webp", ".gif")
_SET_COMMANDS = [f"ads_{k}" for k in SLOTS]
_VIDEO_KEYS = [k for k, (slot, _) in SLOTS.items() if slot in own_shortener.VIDEO_SLOTS]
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


def _find_video(message):
    """The video (or video file / GIF-animation) sent with the command, or in the message it replies to."""
    for m in (message, message.reply_to_message):
        if not m:
            continue
        v = m.video or m.animation
        if v:
            return m, v.file_id, (v.mime_type or "video/mp4"), v.file_size or 0
        doc = m.document
        if doc and (doc.mime_type or "") in own_shortener.AD_VIDEO_TYPES:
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
    video_line = (f"• Send a <b>video</b> with the caption <code>/{cmd} https://your-link.com</code> (plays on the page)\n"
                  if cmd.split("_", 1)[1] in _VIDEO_KEYS else "")
    return (
        f"<b>{html.escape(label)}</b>\n\n"
        f"{video_line}"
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

        # --- a VIDEO sent to the bot (page 3 top): saved and played on the page ---
        if slot in own_shortener.VIDEO_SLOTS:
            vid = _find_video(message)
            if vid:
                _src, file_id, mime, size = vid
                limit = own_shortener.MAX_AD_VIDEO_BYTES
                if size and size > limit:
                    return await message.reply_text(
                        f"❌ That video is too big ({size / 1_000_000:.1f} MB, max {limit // 1_000_000} MB). "
                        "Send a shorter / smaller clip as a normal video.")
                wait = await message.reply_text("⏳ Saving the video...")
                buf = await client.download_media(file_id, in_memory=True)
                data = buf.getvalue() if hasattr(buf, "getvalue") else bytes(buf)
                dest = urls[0] if urls else None
                await own_shortener.set_video(slot, mime, data, dest or "")
                text = (f"✅ Video saved in <b>{html.escape(label)}</b> ({len(data) / 1_000_000:.1f} MB).\n"
                        f"Opens: {html.escape(dest) if dest else 'nothing (video only)'}\n"
                        "Live in ~20 seconds. Check it with <code>/own_shortener test</code> (page 3).\n"
                        "If you also want a photo for when the video cannot play, send a photo with "
                        f"<code>/{cmd}</code>.")
                try:
                    return await wait.edit_text(text, parse_mode=_HTML)
                except Exception:
                    return await message.reply_text(text, parse_mode=_HTML)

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
            note = ("\nThis photo shows when there is no video, or when the video cannot play."
                    if slot in own_shortener.VIDEO_SLOTS else "")
            return await message.reply_text(
                f"✅ Banner saved in <b>{html.escape(label)}</b>.\n"
                f"Opens: {html.escape(dest) if dest else 'nothing (picture only)'}\n"
                f"Live in ~20 seconds. Check it with <code>/own_shortener test</code>.{note}", parse_mode=_HTML)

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
    vids = own_shortener.video_info()
    lines = []
    for k, (slot, label) in SLOTS.items():
        line = f"/ads_{k} - {html.escape(label)}: {names[src[slot]]}"
        if slot in own_shortener.VIDEO_SLOTS:
            v = vids.get(slot)
            line += (f"\n      🎬 video: ✅ saved ({(v.get('size') or 0) / 1_000_000:.1f} MB)" if v else "\n      🎬 video: ⬜ none")
        lines.append(line)
    await message.reply_text(
        "📢 <b>Goflix shortener ads</b>\n\n" + "\n".join(lines) + "\n\n"
        "Page 3 top video: send a <b>video</b> with the caption <code>/ads_p30 https://your-link.com</code>\n"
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
    video_only = False
    if arg.endswith("video") and arg[:-5] in _VIDEO_KEYS:
        arg, video_only = arg[:-5], True
    if arg == "all":
        keys = list(SLOTS)
    elif arg in SLOTS:
        keys = [arg]
    else:
        return await message.reply_text(
            "Use <code>/ads_clear p21</code> (p21, p22, p30, p31, p32, p33, head) or <code>/ads_clear all</code>.\n"
            "<code>/ads_clear p30video</code> removes only the page 3 video.",
            parse_mode=_HTML)
    try:
        for k in keys:
            slot = SLOTS[k][0]
            if not video_only:
                await own_shortener.clear_ad(slot)
            if slot in own_shortener.VIDEO_SLOTS:
                await own_shortener.clear_video(slot)
        if video_only:
            return await message.reply_text("✅ Page 3 video removed (the photo / banner of that slot stays).")
        await message.reply_text("✅ Emptied: " + ", ".join(SLOTS[k][1] for k in keys) +
                                 "\nA slot with no ad shows the \"Your ad can be here\" box again.")
    except Exception as e:
        await message.reply_text(f"❌ Failed: <code>{html.escape(str(e))}</code>", parse_mode=_HTML)
