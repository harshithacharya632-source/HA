# database/promo_db.py
# ---------------------------------------------------------------------
# Storage for promo codes (collection `promo_codes`).
#
# One document per code:
#   code, seconds (premium given per redeem), max_uses, uses_left,
#   created_by, created_at, expires_at (None = never), valid_seconds,
#   for_user (None = anyone), note, revoked,
#   redeemed [{id, name, username, at}], redeemed_ids [id, ...]
#
# Works on one database AND on the multi-database setup (DB2_URI, DB3_URI ...) because
# it only uses `db.db.promo_codes`, like every other collection.
#
# Redeem is ATOMIC: one conditional update takes a use and records the user, so two people
# (or a double tap) can never use the last slot of a code twice. If giving the premium fails
# afterwards, the use is given back.
# ---------------------------------------------------------------------
import datetime
import logging

from pymongo.errors import DuplicateKeyError

from promo_utils import new_promo_code, status_of

logger = logging.getLogger(__name__)


def _now():
    return datetime.datetime.now()


class PromoStore:
    def __init__(self, db, specs=None):
        """db = the bot's Database object. specs = users_chats_db._COLLECTION_SPECS (optional):
        makes the multi-database wrapper keep promo codes unique across all databases."""
        self._db = db
        if specs is not None:
            specs.setdefault("promo_codes", dict(key_field="code", unique_field="code", exact_count=True))
        self._col = None
        self._index_done = False

    @property
    def col(self):
        if self._col is None:
            self._col = self._db.db.promo_codes
        return self._col

    async def ensure_index(self):
        """Best effort: unique index on `code` (the multi-database wrapper checks uniqueness itself)."""
        if self._index_done:
            return
        self._index_done = True
        try:
            await self.col.create_index("code", unique=True)
        except Exception as e:
            logger.info(f"[promo] index not created (fine): {e}")

    # ── create / read ────────────────────────────────────────────────────
    async def create(self, *, seconds, max_uses, valid_seconds, created_by, for_user=None, note="", code=None):
        """Create ONE code. Custom `code` that already exists -> DuplicateKeyError."""
        await self.ensure_index()
        now = _now()
        base = {
            "seconds": int(seconds), "max_uses": int(max_uses), "uses_left": int(max_uses),
            "created_by": int(created_by), "created_at": now,
            "valid_seconds": int(valid_seconds) if valid_seconds else None,
            "expires_at": now + datetime.timedelta(seconds=int(valid_seconds)) if valid_seconds else None,
            "for_user": int(for_user) if for_user else None,
            "note": note or "", "revoked": False, "redeemed": [], "redeemed_ids": [],
        }
        if code:
            doc = dict(base, code=code)
            await self.col.insert_one(dict(doc))
            return doc
        for _ in range(10):
            doc = dict(base, code=new_promo_code())
            try:
                await self.col.insert_one(dict(doc))
                return doc
            except DuplicateKeyError:
                continue
        raise RuntimeError("could not generate a unique promo code")

    async def get(self, code):
        return await self.col.find_one({"code": code})

    async def all_codes(self):
        docs = [d async for d in self.col.find({})]
        docs.sort(key=lambda d: d.get("created_at") or datetime.datetime.min, reverse=True)
        return docs

    # ── revoke / clean ───────────────────────────────────────────────────
    async def revoke(self, code):
        res = await self.col.update_one({"code": code, "revoked": {"$ne": True}},
                                        {"$set": {"revoked": True, "revoked_at": _now()}})
        return bool(res and res.modified_count == 1)

    async def clean(self):
        """Delete codes that can not be used any more (used up / expired / revoked). Returns how many."""
        now = _now()
        n = 0
        for d in await self.all_codes():
            if status_of(d, now) != "active":
                res = await self.col.delete_one({"code": d["code"]})
                n += 1 if res and res.deleted_count else 0
        return n

    # ── redeem ───────────────────────────────────────────────────────────
    @staticmethod
    def _problem(doc, uid, now):
        """Why `uid` can not use this code right now (None = fine)."""
        if not doc or doc.get("revoked"):
            return "invalid"
        if doc.get("expires_at") and doc["expires_at"] <= now:
            return "expired"
        if doc.get("for_user") and int(doc["for_user"]) != uid:
            return "not_for_you"
        if uid in (doc.get("redeemed_ids") or []):
            return "already"
        if int(doc.get("uses_left") or 0) <= 0:
            return "used_up"
        return None

    async def redeem(self, code, uid, name="", username=""):
        """Give the premium of `code` to `uid`.
        Returns (status, info): ok | invalid | expired | not_for_you | already | used_up | error"""
        uid = int(uid)
        now = _now()
        doc = await self.get(code)
        bad = self._problem(doc, uid, now)
        if bad:
            return bad, doc
        rec = {"id": uid, "name": name or "", "username": username or "", "at": now}
        res = await self.col.update_one(
            {"code": code, "revoked": {"$ne": True}, "uses_left": {"$gt": 0}, "redeemed_ids": {"$ne": uid},
             "$or": [{"expires_at": None}, {"expires_at": {"$gt": now}}]},
            {"$inc": {"uses_left": -1}, "$push": {"redeemed": rec, "redeemed_ids": uid}},
        )
        if not res or res.modified_count != 1:                       # somebody was faster
            doc = await self.get(code)
            return (self._problem(doc, uid, now) or "used_up"), doc
        try:
            existing = await self._db.get_user(uid)
            cur = existing.get("expiry_time") if existing else None
            base = cur if isinstance(cur, datetime.datetime) and cur > now else now
            new_exp = base + datetime.timedelta(seconds=int(doc["seconds"]))
            await self._db.update_user({"id": uid, "expiry_time": new_exp,
                                        "expiry_reminder_sent": False, "expired_notified": False})
        except Exception as e:                                       # premium NOT given -> give the use back
            logger.error(f"[promo] {code}: could not give premium to {uid}: {e}")
            try:
                await self.col.update_one({"code": code},
                                          {"$inc": {"uses_left": 1},
                                           "$pull": {"redeemed": {"id": uid}, "redeemed_ids": uid}})
            except Exception as e2:
                logger.error(f"[promo] CRITICAL could not give the use of {code} back after failed grant to {uid}: {e2}")
            return "error", e
        fresh = await self.get(code) or doc
        return "ok", {"doc": fresh, "new_expiry": new_exp, "seconds": int(doc["seconds"])}
