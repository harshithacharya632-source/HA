# private_req.py
# ---------------------------------------------------------------------
# Goflix privacy for GROUP searches.
#
# When a user deletes the movie name they typed in the group, the bot's result
# message must stop showing that user's name / tag ("Requested By ➤ @user") and
# show "Goflix Private" instead - straight away.
#
# Telegram does NOT tell a bot when a group message is deleted (the bot API has no
# such event), so this watches instead: every few seconds ONE get_messages() call per
# group checks all the search messages that still have a live result. As soon as one
# is gone, the requester's tag in the bot's result message is replaced by
# PRIVATE_NAME (buttons kept). Later re-renders of that result (Next / Back page in
# text mode) stay masked through hide_if_private(). If Telegram ever does deliver a
# "deleted message" update, plugins/private_req_handler.py reacts to it instantly.
#
# Koyeb env vars (all optional):
#   PRIVATE_NAME=Goflix Private     what is shown instead of the user's name
#   PRIVATE_POLL_SECONDS=3          how often deletions are checked
#   PRIVATE_WATCH_SECONDS=900       how long a search is watched after its result
# ---------------------------------------------------------------------
import asyncio
import logging
import os
import re
import time
from functools import lru_cache

from pyrogram.errors import FloodWait, MessageNotModified

logger = logging.getLogger(__name__)

PRIVATE_NAME = os.environ.get("PRIVATE_NAME", "Goflix Private")
POLL_SECONDS = max(1.0, float(os.environ.get("PRIVATE_POLL_SECONDS", 3)))
WATCH_SECONDS = int(os.environ.get("PRIVATE_WATCH_SECONDS", 900))
HIDDEN_TTL = 24 * 3600          # a masked result stays masked for a day (re-renders)
MAX_WATCHED = 3000              # safety cap, memory only

_WATCH = {}     # (chat_id, search_msg_id) -> {"client", "uid", "bot_ids": set(), "until"}
_DELETED = {}   # (chat_id, search_msg_id) -> {"uid", "until"}  (already deleted by the user)
_HIDDEN = {}    # (chat_id, bot_msg_id)    -> (until, uid)      (result already masked)
_watcher_task = None


@lru_cache(maxsize=512)
def _mention_re(uid):
    return re.compile(r"""<a\s+href=["']tg://user\?id=%d["']\s*>.*?</a>""" % int(uid), re.I | re.S)


def mask_requester(text, uid):
    """Replace the user's tag (<a href="tg://user?id=UID">Name</a>) with PRIVATE_NAME."""
    if not text or not uid:
        return text
    return _mention_re(int(uid)).sub(PRIVATE_NAME, text)


def hide_if_private(message, text, uid=None):
    """Call on any caption that is REBUILT for an existing result message: if the
    requester already deleted their search, the rebuilt text stays anonymous."""
    try:
        info = _HIDDEN.get((message.chat.id, message.id))
        if not info:
            return text
        text = mask_requester(text, info[1])
        if uid and uid != info[1]:
            text = mask_requester(text, uid)
    except Exception:
        logger.exception("hide_if_private failed")
    return text


def _prune(now):
    for d in (_WATCH, _DELETED):
        for k in [k for k, v in d.items() if v["until"] <= now]:
            d.pop(k, None)
    for k in [k for k, v in _HIDDEN.items() if v[0] <= now]:
        _HIDDEN.pop(k, None)
    if len(_HIDDEN) > 5000:
        for k in sorted(_HIDDEN, key=lambda x: _HIDDEN[x][0])[:len(_HIDDEN) - 5000]:
            _HIDDEN.pop(k, None)


def track_request(client, search_msg, bot_msg):
    """Call right after the bot posts (or replaces) its result message for a group
    search. `search_msg` = the user's message, `bot_msg` = the bot's result message."""
    try:
        user = getattr(search_msg, "from_user", None)
        chat = getattr(search_msg, "chat", None)
        if not user or not chat or not bot_msg:
            return
        ctype = str(getattr(getattr(chat, "type", ""), "name", chat.type)).lower()
        if "private" in ctype or ctype == "bot":
            return                      # in a PM nobody else sees the name
        now = time.time()
        _prune(now)
        key = (chat.id, search_msg.id)
        if key in _DELETED:             # user already deleted it: mask this new message at once
            _HIDDEN[(chat.id, bot_msg.id)] = (now + HIDDEN_TTL, user.id)
            asyncio.get_running_loop().create_task(_mask_one(client, chat.id, bot_msg.id, user.id))
            return
        entry = _WATCH.get(key)
        if entry is None:
            if len(_WATCH) >= MAX_WATCHED:
                return
            entry = _WATCH[key] = {"client": client, "uid": user.id, "bot_ids": set(), "until": now + WATCH_SECONDS}
        entry["bot_ids"].add(bot_msg.id)
        _ensure_watcher()
    except Exception:
        logger.exception("track_request failed")


def _ensure_watcher():
    global _watcher_task
    if _watcher_task is None or _watcher_task.done():
        _watcher_task = asyncio.get_running_loop().create_task(_watch_loop())


async def _watch_loop():
    while True:
        await asyncio.sleep(POLL_SECONDS)
        _prune(time.time())
        if not _WATCH:
            return                      # nothing left to watch; restarted by the next track_request
        groups = {}
        for (chat_id, mid), e in list(_WATCH.items()):
            groups.setdefault((chat_id, id(e["client"])), (e["client"], chat_id, []))[2].append(mid)
        for client, chat_id, ids in groups.values():
            for i in range(0, len(ids), 100):
                try:
                    msgs = await client.get_messages(chat_id, ids[i:i + 100])
                except FloodWait as fw:
                    await asyncio.sleep(min(fw.value, 30))
                    continue
                except Exception as e:
                    logger.debug("private_req: get_messages failed in %s: %r", chat_id, e)
                    continue
                if not isinstance(msgs, list):
                    msgs = [msgs]
                for m in msgs:
                    if m is not None and getattr(m, "empty", False):
                        await _on_search_deleted(chat_id, m.id)


async def _on_search_deleted(chat_id, search_id):
    key = (chat_id, search_id)
    entry = _WATCH.pop(key, None)
    if not entry:
        return
    now = time.time()
    _DELETED[key] = {"uid": entry["uid"], "until": now + WATCH_SECONDS}
    for bid in list(entry["bot_ids"]):
        _HIDDEN[(chat_id, bid)] = (now + HIDDEN_TTL, entry["uid"])
        await _mask_one(entry["client"], chat_id, bid, entry["uid"])


async def _mask_one(client, chat_id, bot_msg_id, uid):
    """Edit one bot message: requester's tag -> PRIVATE_NAME, buttons kept."""
    for attempt in (1, 2):
        try:
            m = await client.get_messages(chat_id, bot_msg_id)
            if not m or getattr(m, "empty", False):
                return                  # already deleted (result expired / replaced)
            body = m.caption if m.caption else m.text
            if not body:
                return
            html = body.html
            new = mask_requester(html, uid)
            if new == html:
                return
            if m.caption:
                await m.edit_caption(new, reply_markup=m.reply_markup)
            else:
                await m.edit_text(new, reply_markup=m.reply_markup, disable_web_page_preview=True)
            return
        except MessageNotModified:
            return
        except FloodWait as fw:
            if attempt == 2:
                return
            await asyncio.sleep(min(fw.value, 30))
        except Exception as e:
            logger.debug("private_req: could not mask %s/%s: %r", chat_id, bot_msg_id, e)
            return


async def on_deleted(client, messages):
    """Instant path, used only if Telegram delivers a 'messages deleted' update."""
    for m in messages:
        chat = getattr(m, "chat", None)
        if chat is not None and (chat.id, m.id) in _WATCH:
            await _on_search_deleted(chat.id, m.id)
