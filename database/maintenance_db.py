# Goflix Maintenance Mode - state storage
#
# The ON/OFF state lives in MongoDB (so it survives a Koyeb restart) AND in
# memory (so checking it on every incoming update costs nothing).
#
# NOTE: this state is kept in a normal module (not inside plugins/) on purpose.
# bot.py imports every plugins/*.py file a second time, which would create a
# second copy of any variable that lives inside a plugin file.

import time
import logging
import asyncio
from concurrent.futures import ThreadPoolExecutor

import pymongo
from info import OTHER_DB_URI, DATABASE_NAME

logger = logging.getLogger(__name__)

_client = pymongo.MongoClient(OTHER_DB_URI)
_col = _client[DATABASE_NAME]["maintenance_mode"]
_DOC_ID = "global"
_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="maintdb")

_state = {"enabled": False, "reason": "", "by": None, "since": None}
_loaded = False
_last_try = 0.0
_lock = None


async def _in_thread(fn, *args):
    return await asyncio.get_running_loop().run_in_executor(_POOL, fn, *args)


async def ensure_loaded():
    """Load the saved state from MongoDB once. Retries every 30s if Mongo fails."""
    global _loaded, _last_try, _lock
    if _loaded:
        return
    if _lock is None:
        _lock = asyncio.Lock()
    async with _lock:
        if _loaded or time.time() - _last_try < 30:
            return
        _last_try = time.time()
        try:
            doc = await _in_thread(_col.find_one, {"_id": _DOC_ID})
            if doc:
                _state.update(
                    enabled=bool(doc.get("enabled", False)),
                    reason=doc.get("reason", "") or "",
                    by=doc.get("by"),
                    since=doc.get("since"),
                )
            _loaded = True
        except Exception as e:
            logger.error(f"maintenance_db load failed: {e}")


def is_on() -> bool:
    return _state["enabled"]


def get_state() -> dict:
    return dict(_state)


async def set_mode(enabled: bool, reason: str = "", by=None) -> dict:
    """Turn maintenance on/off. Memory is updated first so it applies instantly."""
    global _loaded
    _state.update(
        enabled=enabled,
        reason=reason if enabled else "",
        by=by,
        since=int(time.time()),
    )
    _loaded = True
    try:
        await _in_thread(
            lambda: _col.update_one({"_id": _DOC_ID}, {"$set": dict(_state)}, upsert=True)
        )
    except Exception as e:
        logger.error(f"maintenance_db save failed: {e}")
    return dict(_state)
