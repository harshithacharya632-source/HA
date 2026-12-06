# premium_share.py
# ---------------------------------------------------------------------
# Small helpers for the two "share premium" features:
#   * /premium_transfer  - move your FULL premium to a friend / family member
#   * /login             - log other accounts in to YOUR premium with a code
# Pure helpers only (no database, no Telegram) so every file can import it safely.
#
# Koyeb env vars (all optional):
#   MAX_LOGIN_DEVICES=2      how many OTHER accounts can be logged in to one premium
#   LOGIN_CODE_MINUTES=15    how long a generated login code stays valid
# ---------------------------------------------------------------------
import datetime
import html
import os
import re
import secrets

MAX_LOGIN_DEVICES = max(1, int(os.environ.get("MAX_LOGIN_DEVICES", 2)))
LOGIN_CODE_MINUTES = max(1, int(os.environ.get("LOGIN_CODE_MINUTES", 15)))

# no I, L, O, 0, 1 -> a code is never misread when typed from a screenshot
_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
_CODE_RE = re.compile(r"^GF-?([A-Z0-9]{4})-?([A-Z0-9]{4})$")


def new_login_code():
    """GF-XXXX-XXXX (8 random characters, ~1 trillion combinations)."""
    a = "".join(secrets.choice(_ALPHABET) for _ in range(8))
    return f"GF-{a[:4]}-{a[4:]}"


def normalize_code(text):
    """'gf abcd efgh' / 'GFABCDEFGH' / 'GF-ABCD-EFGH'  ->  'GF-ABCD-EFGH'  (None if it is not a code)."""
    t = re.sub(r"\s+", "", text or "").upper()
    m = _CODE_RE.match(t)
    return f"GF-{m.group(1)}-{m.group(2)}" if m else None


def fmt_remaining(td):
    """timedelta -> '12d 4h 10m' (same idea as the /myplan text)."""
    secs = max(0, int(td.total_seconds()))
    d, rem = divmod(secs, 86400)
    h_, rem = divmod(rem, 3600)
    m, _ = divmod(rem, 60)
    parts = []
    if d:
        parts.append(f"{d}d")
    if h_:
        parts.append(f"{h_}h")
    if m or not parts:
        parts.append(f"{m}m")
    return " ".join(parts)


def fmt_expiry(dt):
    """datetime -> '13/07/2026 7:16 AM' (same style as /myplan)."""
    hour = dt.strftime("%I").lstrip("0") or "12"
    return f"{dt.strftime('%d/%m/%Y')} {hour}:{dt.strftime('%M')} {dt.strftime('%p')}"


def h(text):
    """HTML-escape a name before putting it in a message."""
    return html.escape(str(text or ""), quote=False)


def mention(user_id, name):
    return f'<a href="tg://user?id={int(user_id)}">{h(name) or "User"}</a>'
