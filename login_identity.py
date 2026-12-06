# login_identity.py
# ---------------------------------------------------------------------
# While an account is logged in (/login) to another account's premium, the bot shows
# THAT account's name (e.g. "Lumo") for it - in /start, the premium search banner and the
# "Requested By" line of search results. After logout the user's own name shows again.
#
#   shown_mention(user)              -> HTML name to print for `user`
#   apply_identity(text, user)       -> `text` with the user's own tag swapped for that name
#
# Only the TEXT of the name changes: the link still points at the real user, so nobody else
# is pinged and "Goflix Private" (private_req.py) keeps working. Admin/log messages are not
# touched - the admins always see the real user.
# ---------------------------------------------------------------------
import html
import logging
import re

from database.users_chats_db import db

logger = logging.getLogger(__name__)


async def shown_mention(user):
    try:
        ident = await db.get_login_identity(user.id)
        if ident and ident[1]:
            return f'<a href="tg://user?id={user.id}">{html.escape(str(ident[1]), quote=False)}</a>'
    except Exception as e:
        logger.warning(f"[login_identity] lookup failed for {getattr(user, 'id', '?')}: {e}")
    return user.mention


async def apply_identity(text, user):
    if not text or user is None:
        return text
    shown = await shown_mention(user)
    if shown == user.mention:
        return text
    rx = re.compile(r"""<a\s+href=["']tg://user\?id=%d["']\s*>.*?</a>""" % int(user.id), re.I | re.S)
    return rx.sub(lambda m: shown, text)
