import asyncio
import time
from concurrent.futures import ThreadPoolExecutor
import pymongo
from info import OTHER_DB_URI, DATABASE_NAME
from database.swr_cache import refresh_in_background
from pyrogram import enums
import logging
logger = logging.getLogger(__name__)
logger.setLevel(logging.ERROR)

myclient = pymongo.MongoClient(
    OTHER_DB_URI,
    serverSelectionTimeoutMS=10000,
    connectTimeoutMS=10000,
    maxIdleTimeMS=120000,     # idle connections are replaced by fresh ones in the background
    minPoolSize=1,
)
mydb = myclient[DATABASE_NAME]

# SPEED FIX: get_filters() runs on EVERY group message (to look for a manual filter) and used to
# call pymongo (blocking) straight inside `async def`, freezing the whole bot while Mongo
# answered. Now it runs in a worker thread and the keyword list of a group is cached for 60 s;
# add_filter / delete_filter / del_all clear the cache so changes apply immediately.
_FILTERS_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="filtersdb")
_FILTERS_TTL = 60
_FILTERS_CACHE = {}



async def add_filter(grp_id, text, reply_text, btn, file, alert):
    mycol = mydb[str(grp_id)]
    # mycol.create_index([('text', 'text')])

    data = {
        'text':str(text),
        'reply':str(reply_text),
        'btn':str(btn),
        'file':str(file),
        'alert':str(alert)
    }

    try:
        mycol.update_one({'text': str(text)},  {"$set": data}, upsert=True)
    except:
        logger.exception('Some error occured!', exc_info=True)
    _FILTERS_CACHE.pop(str(grp_id), None)
             
     
async def find_filter(group_id, name):
    mycol = mydb[str(group_id)]
    
    query = mycol.find( {"text":name})
    # query = mycol.find( { "$text": {"$search": name}})
    try:
        for file in query:
            reply_text = file['reply']
            btn = file['btn']
            fileid = file['file']
            try:
                alert = file['alert']
            except:
                alert = None
        return reply_text, btn, alert, fileid
    except:
        return None, None, None, None


def _get_filters_blocking(group_id):
    mycol = mydb[str(group_id)]

    texts = []
    query = mycol.find()
    try:
        for file in query:
            text = file['text']
            texts.append(text)
    except:
        pass
    return texts


def _refresh_filters(key, group_id, before):
    def _store(texts):
        # only if add_filter / delete_filter / del_all did not clear this entry meanwhile
        if _FILTERS_CACHE.get(key) is before:
            _FILTERS_CACHE[key] = (time.time(), texts)
    refresh_in_background(
        ("filters", key),
        lambda: asyncio.get_running_loop().run_in_executor(_FILTERS_POOL, _get_filters_blocking, group_id),
        _store,
    )


async def get_filters(group_id):
    key = str(group_id)
    hit = _FILTERS_CACHE.get(key)
    if hit:
        if time.time() - hit[0] >= _FILTERS_TTL:
            _refresh_filters(key, group_id, hit)     # out of date: use it now, refresh quietly
        return list(hit[1])
    texts = await asyncio.get_running_loop().run_in_executor(_FILTERS_POOL, _get_filters_blocking, group_id)
    if len(_FILTERS_CACHE) > 2000:
        _FILTERS_CACHE.clear()
    _FILTERS_CACHE[key] = (time.time(), texts)
    return list(texts)


async def delete_filter(message, text, group_id):
    mycol = mydb[str(group_id)]
    
    myquery = {'text':text }
    query = mycol.count_documents(myquery)
    if query == 1:
        mycol.delete_one(myquery)
        _FILTERS_CACHE.pop(str(group_id), None)
        await message.reply_text(
            f"'`{text}`'  deleted. I'll not respond to that filter anymore.",
            quote=True,
            parse_mode=enums.ParseMode.MARKDOWN
        )
    else:
        await message.reply_text("Couldn't find that filter!", quote=True)


async def del_all(message, group_id, title):
    if str(group_id) not in mydb.list_collection_names():
        await message.edit_text(f"Nothing to remove in {title}!")
        return

    mycol = mydb[str(group_id)]
    try:
        mycol.drop()
        _FILTERS_CACHE.pop(str(group_id), None)
        await message.edit_text(f"All filters from {title} has been removed")
    except:
        await message.edit_text("Couldn't remove all filters from group!")
        return


async def count_filters(group_id):
    mycol = mydb[str(group_id)]

    count = mycol.count()
    return False if count == 0 else count


async def filter_stats():
    collections = mydb.list_collection_names()

    if "CONNECTION" in collections:
        collections.remove("CONNECTION")

    totalcount = 0
    for collection in collections:
        mycol = mydb[collection]
        count = mycol.count()
        totalcount += count

    totalcollections = len(collections)

    return totalcollections, totalcount

# =========================
# GET FILE LANGUAGE (NEW)
# =========================
async def get_file_language_by_text(text: str, group_id: int):
    """
    Fetch language info from filter DB using filter text or filename
    """
    mycol = mydb[str(group_id)]

    data = mycol.find_one(
        {"text": text},
        {"language": 1}
    )

    if not data:
        return "Unknown"

    lang = data.get("language")

    if isinstance(lang, list):
        return ", ".join(lang)

    return lang or "Unknown"
