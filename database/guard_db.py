# Goflix Guard DB - by Harshi

import asyncio
import copy
import time
from concurrent.futures import ThreadPoolExecutor
import pymongo
from datetime import datetime
from info import OTHER_DB_URI, DATABASE_NAME
from database.swr_cache import refresh_in_background

# maxIdleTimeMS / minPoolSize: a connection that sat idle is closed and replaced by a fresh one in
# the background, so the next message never has to use a half-dead connection.
myclient = pymongo.MongoClient(
    OTHER_DB_URI,
    serverSelectionTimeoutMS=10000,
    connectTimeoutMS=10000,
    maxIdleTimeMS=120000,
    minPoolSize=1,
)
mydb     = myclient[DATABASE_NAME]

guard_settings_col = mydb["guard_settings"]
user_warns_col     = mydb["user_warns"]
guard_banned_col   = mydb["guard_banned"]


# ── Settings ──────────────────────────────────────────────────────────────────

# SPEED FIX: these used to call pymongo (BLOCKING) directly inside `async def`, on EVERY group
# message and EVERY private message. While Mongo answered, the whole bot's event loop was frozen
# (no other search, button or message was handled), so searches queued behind each other.
# Now: the blocking call runs in a worker thread, and the guard settings of a chat are cached for
# a few seconds. update_settings() clears the cache, so a changed setting applies at once.
_GUARD_POOL = ThreadPoolExecutor(max_workers=6, thread_name_prefix="guarddb")
_SETTINGS_TTL = 30
_SETTINGS_CACHE = {}


async def _in_thread(fn, *args):
    return await asyncio.get_running_loop().run_in_executor(_GUARD_POOL, fn, *args)


def _default_settings(chat_id):
    return {
        "chat_id":       chat_id,
        "enabled":       False,
        "link_guard":    True,
        "forward_guard": True,
        "longmsg_guard": True,
        "word_limit":    100,
        "warn1_mute":    30,
        "warn2_mute":    180,
    }


async def _load_settings(chat_id: int) -> dict:
    doc = await _in_thread(guard_settings_col.find_one, {"chat_id": chat_id})
    return doc if doc else _default_settings(chat_id)


def _refresh_settings(chat_id: int, before):
    def _store(result):
        # only if nobody changed / cleared this entry while we were loading
        if _SETTINGS_CACHE.get(chat_id) is before:
            _SETTINGS_CACHE[chat_id] = (time.time(), result)
    refresh_in_background(("guard_settings", chat_id), lambda: _load_settings(chat_id), _store)


async def get_settings(chat_id: int) -> dict:
    hit = _SETTINGS_CACHE.get(chat_id)
    if hit:
        if time.time() - hit[0] >= _SETTINGS_TTL:
            _refresh_settings(chat_id, hit)      # out of date: use it now, refresh quietly
        return copy.deepcopy(hit[1])
    result = await _load_settings(chat_id)
    if len(_SETTINGS_CACHE) > 2000:
        _SETTINGS_CACHE.clear()
    _SETTINGS_CACHE[chat_id] = (time.time(), result)
    return copy.deepcopy(result)

async def update_settings(chat_id: int, data: dict):
    try:
        await _in_thread(
            lambda: guard_settings_col.update_one(
                {"chat_id": chat_id},
                {"$set": data},
                upsert=True
            )
        )
    finally:
        _SETTINGS_CACHE.pop(chat_id, None)
        _PENDING_CACHE.clear()      # a pending "send me the value" state may have started / ended

# SPEED FIX: get_pending_chats() ran on EVERY private message (twice: pm_text and pm_value_listener)
# as a database query, before the movie search could start. Pending states are only created and
# cleared through update_settings() above, which empties this cache, so the answer stays exact while
# normal users' messages are answered from memory.
_PENDING_CACHE = {}
_PENDING_TTL = 300


def _load_pending(admin_id: int):
    return _in_thread(lambda: list(guard_settings_col.find({
        "_pending_admin": admin_id,
        "_pending_field": {"$exists": True, "$ne": None}
    })))


def _refresh_pending(admin_id: int, before):
    def _store(docs):
        if _PENDING_CACHE.get(admin_id) is before:
            _PENDING_CACHE[admin_id] = (time.time(), docs)
    refresh_in_background(("guard_pending", admin_id), lambda: _load_pending(admin_id), _store)


async def get_pending_chats(admin_id: int) -> list:
    hit = _PENDING_CACHE.get(admin_id)
    if hit:
        if time.time() - hit[0] >= _PENDING_TTL:
            _refresh_pending(admin_id, hit)      # out of date: use it now, refresh quietly
        return copy.deepcopy(hit[1])
    docs = await _load_pending(admin_id)
    if len(_PENDING_CACHE) > 20000:
        _PENDING_CACHE.clear()
    _PENDING_CACHE[admin_id] = (time.time(), docs)
    return copy.deepcopy(docs)


# ── Warns ─────────────────────────────────────────────────────────────────────

async def add_warn(chat_id: int, user_id: int) -> int:
    doc = user_warns_col.find_one({"chat_id": chat_id, "user_id": user_id})
    if doc:
        new_count = doc["warns"] + 1
        user_warns_col.update_one(
            {"chat_id": chat_id, "user_id": user_id},
            {"$set": {"warns": new_count}}
        )
        return new_count
    else:
        user_warns_col.insert_one({
            "chat_id": chat_id,
            "user_id": user_id,
            "warns":   1
        })
        return 1

async def get_warns(chat_id: int, user_id: int) -> int:
    doc = user_warns_col.find_one({"chat_id": chat_id, "user_id": user_id})
    return doc["warns"] if doc else 0

async def reset_warns(chat_id: int, user_id: int):
    user_warns_col.delete_one({"chat_id": chat_id, "user_id": user_id})


# ── Ban log ───────────────────────────────────────────────────────────────────

async def log_ban(chat_id: int, user_id: int):
    guard_banned_col.update_one(
        {"chat_id": chat_id, "user_id": user_id},
        {"$set": {
            "chat_id":   chat_id,
            "user_id":   user_id,
            "banned_at": datetime.utcnow()
        }},
        upsert=True
    )

async def remove_ban_log(chat_id: int, user_id: int):
    guard_banned_col.delete_one({"chat_id": chat_id, "user_id": user_id})

async def get_all_banned(chat_id: int) -> list:
    return list(guard_banned_col.find({"chat_id": chat_id}).sort("banned_at", -1))
