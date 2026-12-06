# promo_utils.py
# ---------------------------------------------------------------------
# Pure helpers for the promo-code feature (no database, no Telegram).
#   plugins/promo_codes.py     commands + buttons
#   database/promo_db.py       storage + atomic redeem
# ---------------------------------------------------------------------
import datetime
import re
import secrets

# no I, L, O, 0, 1 -> a code is never misread when typed from a screenshot
_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
PROMO_PREFIX = "GFP"                      # generated codes look like GFP-ABCD-EFGH

MIN_SECONDS = 60                          # shortest premium a code can give (1 min)
MAX_SECONDS = 3650 * 86400                # longest (10 years)
MAX_USES = 1000                           # max people per code
MAX_BULK = 25                             # max codes per /gen_promo
DEFAULT_VALID_DAYS = 30                   # a code stops working after this unless valid=never

_UNITS = {
    "min": 60, "mins": 60, "minute": 60, "minutes": 60,
    "h": 3600, "hr": 3600, "hrs": 3600, "hour": 3600, "hours": 3600,
    "d": 86400, "day": 86400, "days": 86400,
    "w": 7 * 86400, "week": 7 * 86400, "weeks": 7 * 86400,
    "month": 30 * 86400, "months": 30 * 86400,
    "y": 365 * 86400, "year": 365 * 86400, "years": 365 * 86400,
}
_DUR_RE = re.compile(r"^(\d{1,6})\s*([a-z]+)$")
_GEN_RE = re.compile(rf"^{PROMO_PREFIX}-?([A-Z0-9]{{4}})-?([A-Z0-9]{{4}})$")
_CUSTOM_RE = re.compile(r"^[A-Z0-9_-]{4,24}$")


def parse_duration(text):
    """'7day' / '1month' / '30min' / '2w'  ->  seconds (0 when it is not a valid duration).
    Same units as /add_premium (min, hour, day, week, month=30d, year=365d)."""
    m = _DUR_RE.match((text or "").strip().lower())
    if not m:
        return 0
    unit = _UNITS.get(m.group(2))
    return int(m.group(1)) * unit if unit else 0


def new_promo_code():
    """GFP-XXXX-XXXX (8 random characters)."""
    a = "".join(secrets.choice(_ALPHABET) for _ in range(8))
    return f"{PROMO_PREFIX}-{a[:4]}-{a[4:]}"


def normalize_promo(text):
    """'gfp abcd efgh' / 'GFPABCDEFGH' -> 'GFP-ABCD-EFGH';  'diwali50' -> 'DIWALI50'.
    None when it cannot be a promo code."""
    t = re.sub(r"\s+", "", text or "").upper()
    m = _GEN_RE.match(t)
    if m:
        return f"{PROMO_PREFIX}-{m.group(1)}-{m.group(2)}"
    return t if _CUSTOM_RE.match(t) else None


def valid_custom_code(text):
    """Admin's own code name: 4-24 characters A-Z 0-9 _ -  (None if not allowed)."""
    t = re.sub(r"\s+", "", text or "").upper()
    return t if _CUSTOM_RE.match(t) else None


def status_of(doc, now=None):
    """active | used_up | expired | revoked"""
    now = now or datetime.datetime.now()
    if doc.get("revoked"):
        return "revoked"
    exp = doc.get("expires_at")
    if exp and exp <= now:
        return "expired"
    if int(doc.get("uses_left") or 0) <= 0:
        return "used_up"
    return "active"


STATUS_LABEL = {"active": "✅ Active", "used_up": "🔥 Used up", "expired": "⌛ Expired", "revoked": "🚫 Revoked"}
