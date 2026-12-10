# database/premium_share_db.py
# ---------------------------------------------------------------------
# Database part of /premium_transfer and /login (a mixin for `Database`).
#
#   premium_logins        one record per logged-in account:  device_id -> owner_id
#   premium_login_codes   one record per premium owner:      the code they generated
#   premium_transfers     history of premium transfers (for the admin / disputes)
#
# A logged-in account is premium exactly while the OWNER's premium is active
# (Database.has_premium_access asks _has_linked_premium for anyone who is not premium
# on their own), so every place in the bot - search, files, next episode, Mini App -
# works for them without any other change.
# ---------------------------------------------------------------------
import datetime
import logging
import time

from premium_share import new_login_code

logger = logging.getLogger(__name__)

LINK_CACHE_TTL = 60          # seconds; "is this user logged in to someone's premium?" is cached


def _now():
    return datetime.datetime.now()


class PremiumShareMixin:
    # needs: self.users, self.premium_logins, self.premium_login_codes, self.premium_transfers,
    #        self._link_cache (dict), self.get_user()

    # ── premium helpers ─────────────────────────────────────────────────
    async def own_premium_expiry(self, user_id):
        """The user's OWN active premium expiry, else None (a login via someone else does not count)."""
        data = await self.get_user(int(user_id))
        exp = data.get("expiry_time") if data else None
        return exp if isinstance(exp, datetime.datetime) and exp > _now() else None

    async def get_login_owner(self, user_id, fresh=False):
        """Owner id whose premium this account is logged in to, else None. Cached for 60 s."""
        try:
            uid = int(user_id)
        except (TypeError, ValueError):
            return None
        hit = self._link_cache.get(uid)
        if hit and not fresh and time.monotonic() - hit[1] < LINK_CACHE_TTL:
            return hit[0]
        doc = await self.premium_logins.find_one({"device_id": uid})
        owner = int(doc["owner_id"]) if doc and doc.get("owner_id") is not None else None
        self._link_cache[uid] = (owner, time.monotonic())
        return owner

    async def linked_expiry(self, user_id):
        """Expiry of the premium this account is logged in to (only while it is still active)."""
        owner = await self.get_login_owner(user_id)
        if not owner or owner == int(user_id):
            return None
        return await self.own_premium_expiry(owner)

    async def get_login_identity(self, user_id):
        """(owner_id, owner_name) while this account is logged in to an ACTIVE premium of
        someone else, else None. Used to show the premium account's name (login_identity.py)."""
        owner = await self.get_login_owner(user_id)
        if not owner or owner == int(user_id):
            return None
        odata = await self.get_user(owner)
        exp = odata.get("expiry_time") if odata else None
        if not (isinstance(exp, datetime.datetime) and exp > _now()):
            return None
        return owner, (odata.get("name") or None)

    async def _has_linked_premium(self, user_id):
        """Hot path (every search / file click of a free user): never raises."""
        try:
            return await self.linked_expiry(user_id) is not None
        except Exception as e:
            logger.warning(f"[premium_login] link check failed for {user_id}: {e}")
            return False

    # ── login codes ─────────────────────────────────────────────────────
    async def create_login_code(self, owner_id, ttl_minutes):
        """New single-use code. An older code of this owner is replaced = revoked."""
        now = _now()
        code = new_login_code()
        await self.premium_login_codes.update_one(
            {"owner_id": int(owner_id)},
            {"$set": {"owner_id": int(owner_id), "code": code, "created_at": now,
                      "expires_at": now + datetime.timedelta(minutes=ttl_minutes)}},
            upsert=True,
        )
        return code

    async def get_login_code(self, owner_id):
        """The owner's code document if it is still valid, else None."""
        doc = await self.premium_login_codes.find_one({"owner_id": int(owner_id)})
        if not doc:
            return None
        if doc.get("expires_at") and doc["expires_at"] <= _now():
            await self.premium_login_codes.delete_one({"owner_id": int(owner_id)})
            return None
        return doc

    async def revoke_login_code(self, owner_id):
        res = await self.premium_login_codes.delete_one({"owner_id": int(owner_id)})
        return bool(res and res.deleted_count)

    async def redeem_login_code(self, code, device_id, name, username, max_devices):
        """Log `device_id` in to the premium of whoever generated `code`.
        Returns (status, info):
          ok | invalid | expired | self | has_own | elsewhere | already | owner_inactive | full"""
        now = _now()
        device_id = int(device_id)
        doc = await self.premium_login_codes.find_one({"code": code})
        if not doc:
            return "invalid", None
        owner = int(doc["owner_id"])
        if doc.get("expires_at") and doc["expires_at"] <= now:
            await self.premium_login_codes.delete_one({"owner_id": owner, "code": code})
            return "expired", None
        if owner == device_id:
            return "self", None
        if await self.own_premium_expiry(device_id):
            return "has_own", None
        current = await self.get_login_owner(device_id, fresh=True)
        if current:
            return ("already" if current == owner else "elsewhere"), {"owner_id": current}
        owner_exp = await self.own_premium_expiry(owner)
        if not owner_exp:
            return "owner_inactive", {"owner_id": owner}
        if await self.premium_logins.count_documents({"owner_id": owner}) >= max_devices:
            return "full", {"owner_id": owner}
        # single use: whoever deletes the code first wins
        res = await self.premium_login_codes.delete_one({"owner_id": owner, "code": code})
        if not res or res.deleted_count != 1:
            return "invalid", None
        try:
            await self.premium_logins.update_one(
                {"device_id": device_id},
                {"$set": {"device_id": device_id, "owner_id": owner, "name": name or "",
                          "username": username or "", "linked_at": now}},
                upsert=True,
            )
        except Exception:
            try:                                   # give the code back, the login did not happen
                await self.premium_login_codes.update_one({"owner_id": owner}, {"$set": doc}, upsert=True)
            except Exception:
                pass
            raise
        self._link_cache.pop(device_id, None)
        self._forget_premium()
        count = await self.premium_logins.count_documents({"owner_id": owner})
        return "ok", {"owner_id": owner, "expiry": owner_exp, "devices": count}

    # ── devices ─────────────────────────────────────────────────────────
    async def list_devices(self, owner_id):
        cur = self.premium_logins.find({"owner_id": int(owner_id)})
        devices = [d async for d in cur]
        devices.sort(key=lambda d: d.get("linked_at") or datetime.datetime.min)
        return devices

    async def unlink_device(self, device_id, owner_id=None):
        """Log one account out. Returns its record (or None if it was not logged in)."""
        flt = {"device_id": int(device_id)}
        if owner_id is not None:
            flt["owner_id"] = int(owner_id)
        doc = await self.premium_logins.find_one(flt)
        if not doc:
            return None
        res = await self.premium_logins.delete_one(flt)
        self._link_cache.pop(int(device_id), None)
        self._forget_premium()
        return doc if res and res.deleted_count else None

    async def unlink_all_devices(self, owner_id):
        devices = await self.list_devices(owner_id)
        if devices:
            await self.premium_logins.delete_many({"owner_id": int(owner_id)})
            for d in devices:
                self._link_cache.pop(int(d["device_id"]), None)
            self._forget_premium()
        return devices

    # ── premium transfer ────────────────────────────────────────────────
    async def transfer_premium(self, from_id, to_id, seconds=None):
        """Move premium from from_id to to_id: the FULL remaining time (seconds=None) or a part of it.
        Returns (status, info): ok | no_premium | changed | too_much | error"""
        from_id, to_id = int(from_id), int(to_id)
        now = _now()
        src = await self.get_user(from_id)
        exp = src.get("expiry_time") if src else None
        if not (isinstance(exp, datetime.datetime) and exp > now):
            return "no_premium", None
        remaining = exp - now
        full = seconds is None
        if full:
            delta = remaining
        else:
            seconds = int(seconds)
            # a part must leave the sender at least a minute (otherwise it is the full transfer)
            if seconds <= 0 or seconds >= remaining.total_seconds() - 60:
                return "too_much", {"remaining": remaining}
            delta = datetime.timedelta(seconds=seconds)
        sender_new = None if full else exp - delta
        sender_set = {"expiry_time": sender_new, "premium_transferred_to": to_id, "premium_transferred_at": now}
        if not full:
            sender_set.update({"expiry_reminder_sent": False, "expired_notified": False})
        # 1) take it from the sender. Compare-and-swap on the exact expiry that was just read:
        #    a double click / two bots at once can never move the same premium twice.
        res = await self.users.update_one({"id": from_id, "expiry_time": exp}, {"$set": sender_set})
        if not res or res.modified_count != 1:
            return "changed", None
        self._forget_premium()
        # 2) give it to the receiver (added on top of anything they still have)
        try:
            dst = await self.get_user(to_id)
            dexp = dst.get("expiry_time") if dst else None
            base = dexp if isinstance(dexp, datetime.datetime) and dexp > now else now
            new_exp = base + delta
            await self.update_user({"id": to_id, "expiry_time": new_exp,
                                    "expiry_reminder_sent": False, "expired_notified": False})
        except Exception as e:
            try:                                   # could not credit them -> give it back to the sender
                await self.users.update_one({"id": from_id}, {"$set": {"expiry_time": exp}})
                self._forget_premium()
            except Exception as e2:
                logger.error(f"[premium_transfer] CRITICAL could not restore premium of {from_id} "
                             f"(expiry was {exp}) after failed transfer to {to_id}: {e2}")
            logger.error(f"[premium_transfer] {from_id} -> {to_id} failed: {e}")
            return "error", e
        removed = []
        if full:
            try:                                   # a full transfer also logs out the sender's accounts
                removed = await self.unlink_all_devices(from_id)
            except Exception as e:
                logger.warning(f"[premium_transfer] could not log out devices of {from_id}: {e}")
        try:
            await self.premium_transfers.insert_one({
                "from_id": from_id, "to_id": to_id, "seconds": int(delta.total_seconds()), "full": full,
                "sender_expiry": sender_new, "receiver_expiry": new_exp, "at": now})
        except Exception as e:
            logger.warning(f"[premium_transfer] history write failed: {e}")
        return "ok", {"full": full, "moved": delta, "new_expiry": new_exp, "devices": removed,
                      "sender_expiry": sender_new,
                      "sender_left": (sender_new - now) if sender_new else datetime.timedelta(0)}
