"""Smarter search for plugins/pm_filter.py  -  prefix first, channel names understood, typos fixed.

Put this file in  plugins/  and  smart_search.py  in the repo root (next to bot.py).
pm_filter.py is NOT edited: like admin_plugins/zz_amount_guard.py this file upgrades it in memory
when the bot starts. Delete the file to switch everything off.

What changes for the user
-------------------------
1. PREFIX FIRST.  Files whose title starts with what the user typed come first (newest first, HD
   before HDTC / PreDVD).  Related files (the typed name somewhere inside the title) come AFTER them,
   they used to be hidden completely.
2. CHANNEL / SITE NAMES IN FRONT OF THE TITLE.  "[piro] kantara", "Tamil Blasters Kantara",
   "www 1tamilmv cc Kantara" ... count as "kantara" - for ANY channel name.  A name in front is
   recognised because the same title also exists without it.  (They used to be dropped from the
   list because the file name did not start with the search.)
3. TYPOS.  When nothing is found the bot looks for the closest title that really exists in the
   library: kanthara / kantra / kanatra -> kantara, dhurandar -> dhurandhar, spiderman -> spider man,
   half-typed names, words in the wrong order ...
     - one clear typo  -> the corrected name is searched and the results are shown straight away
     - otherwise       -> up to 5 "did you mean" buttons, best first.  Every button is a title that
                          exists in the library (the old ones came from IMDb and often found nothing).
4. Season / episode / quality screens only use the files that START with the title, so the new
   "related" files never leak into them.

Settings (all optional, Koyeb environment variables)
    SEARCH_TAGS=piro,tamilmv   channel names to always ignore at the start of a file name
    SPELL_AUTOFIX=0            never auto-correct, only show the "did you mean" buttons
    SPELL_LIBRARY_LIMIT=40000  newest files read from EACH file database for the title list

This file never raises while loading: if pm_filter.py is not what it expects, a warning is logged and
the bot keeps working exactly as before.  The matching logic is in smart_search.py.
"""
import asyncio
import importlib
import logging
import os
import sys
from datetime import datetime
from types import SimpleNamespace

logger = logging.getLogger(__name__)

LIB_TTL = 3600                                                    # reload the title list every hour
LIB_LIMIT = int(os.environ.get("SPELL_LIBRARY_LIMIT", 40000))     # newest files read from EACH file database
LOCAL_SPELL_WAIT = 1.2      # seconds the title lookup may take before "not found" is shown first


def _install(pf):
    """Upgrade the loaded pm_filter module `pf` (idempotent)."""
    if getattr(pf, "_SMART_SEARCH_ON", False):
        return
    for need in ("filter_and_rank", "get_cached_season_files", "get_ranked_page", "advantage_spell_chok",
                 "auto_filter", "_normalize_season_episode", "file_cols", "DB_EXECUTOR", "added_ts",
                 "order_hd_first", "script", "SPELL_CHECK"):
        if not hasattr(pf, need):
            raise RuntimeError(f"pm_filter has no '{need}' - search upgrade not installed")

    from smart_search import LibraryIndex, learn, rank_tiers, set_tags

    # ------------------------------------------------------------------
    #  1) RANKING:  prefix first, related after
    # ------------------------------------------------------------------
    def filter_and_rank(files, search):
        """tier 0 = title starts with the search (channel names in front do not matter),
        tier 1 = starts 1-3 words in, tier 2 = inside the title (related),
        tier 3 = only in the junk after the title (listed only if nothing better exists).
        Newest first inside a tier, HD before HDTC / PreDVD."""
        tiers = rank_tiers([f.get("file_name") or "" for f in files], search)
        buckets = ([], [], [], [])
        for f, t in zip(files, tiers):
            f["_tier"] = t
            buckets[t].append(f)
        keep = buckets[:3] if (buckets[0] or buckets[1] or buckets[2]) else buckets[3:]
        out = []
        for bucket in keep:
            bucket.sort(key=lambda f: -pf.added_ts(f))        # newest first (stable)
            out.extend(pf.order_hd_first(bucket))
        return out

    def _prefix_tier_only(files):
        """Season / episode / quality screens: only files whose title STARTS with the search.
        If there are none, the whole list is used so those screens are never empty."""
        if not files:
            return files
        kept = [f for f in files if f.get("_tier", 0) <= 1]
        return kept or files

    orig_cached = pf.get_cached_season_files

    async def get_cached_season_files(chat_id, key, search):
        return _prefix_tier_only(await orig_cached(chat_id, key, search))

    # ------------------------------------------------------------------
    #  2) TITLE LIST of the library (for typo correction + channel names)
    # ------------------------------------------------------------------
    LIB = {"index": None, "ts": 0.0, "task": None, "forced": 0.0}

    def _fetch_names(limit):
        names = []
        for collection in pf.file_cols:
            try:
                cur = collection.find({}, {"file_name": 1}).sort("_id", -1).limit(limit).max_time_ms(25000)
                for doc in cur:
                    n = doc.get("file_name")
                    if n:
                        names.append(n)
            except Exception as e:
                print(f"[smart-search] could not read file names from {getattr(collection, 'full_name', collection)}: {e}")
        return names

    def _build(names):
        tags, bare = learn(names)
        set_tags(tags, bare)
        index = LibraryIndex(names, tags)
        print(f"[smart-search] {len(names)} files -> {len(index)} titles; channel names learned: {sorted(tags) or '-'}")
        return index

    async def _load():
        loop = asyncio.get_running_loop()
        names = await loop.run_in_executor(pf.DB_EXECUTOR, _fetch_names, LIB_LIMIT)
        index = await loop.run_in_executor(None, _build, names)
        LIB["index"] = index
        LIB["ts"] = datetime.now().timestamp()
        return index

    def _task():
        task = LIB["task"]
        if task is None or task.done():
            task = asyncio.ensure_future(_load())
            LIB["task"] = task
            task.add_done_callback(lambda t: t.cancelled() or t.exception())   # never "exception was never retrieved"
        return task

    def _prewarm():
        if LIB["index"] is None or datetime.now().timestamp() - LIB["ts"] >= LIB_TTL:
            _task()

    async def _library(force=False):
        idx = LIB["index"]
        if idx is not None and not force:
            if datetime.now().timestamp() - LIB["ts"] >= LIB_TTL:
                _task()                     # refresh in the background, use the current list meanwhile
            return idx
        try:
            return await asyncio.shield(_task())
        except Exception as e:
            print(f"[smart-search] library load failed: {e}")
            return idx

    async def _resolve(query):
        idx = await _library()
        if idx is None:
            return None
        loop = asyncio.get_running_loop()
        res = await loop.run_in_executor(None, idx.resolve, query)
        now = datetime.now().timestamp()
        if not res and now - LIB["ts"] >= 120 and now - LIB["forced"] >= 120:
            # Nothing close in the list - a movie uploaded minutes ago may simply be missing from it.
            # Reload once (at most every 2 minutes) and try again.
            LIB["forced"] = now
            fresh = await _library(force=True)
            if fresh is not None and fresh is not idx:
                res = await loop.run_in_executor(None, fresh.resolve, query)
        return res

    orig_page = pf.get_ranked_page

    async def get_ranked_page(*args, **kwargs):
        _prewarm()                          # title list: loaded once in the background, then hourly
        return await orig_page(*args, **kwargs)

    # ------------------------------------------------------------------
    #  3) NOTHING FOUND:  typo correction / "did you mean"
    # ------------------------------------------------------------------
    class _FixedSearchQuery:
        """Lets auto_filter() show the corrected-name results exactly like a tapped suggestion
        (in that mode it only uses .message.reply_to_message and .message.delete())."""

        def __init__(self, user_msg):
            async def _no_delete():
                return None
            self.message = SimpleNamespace(reply_to_message=user_msg, delete=_no_delete)

    async def _show_autocorrected(client, msg, reply_msg, res):
        """The typed name was a clear typo of one title in the library: search the corrected name and
        show the results. The year / season / quality words the user typed are kept if that finds
        files, otherwise the corrected name alone is searched. True when results were shown."""
        tries = []
        if res.suffix:
            tries.append(f"{res.autofix} {res.suffix}")
        tries.append(res.autofix)
        for n, cand in enumerate(tries):
            cand = pf._normalize_season_episode(cand)
            key = f"{msg.chat.id}-{msg.id}-fix{n}"
            files, offset, total = await pf.get_ranked_page(msg.chat.id, key, cand, offset=0, max_results=8)
            if files:
                await pf.auto_filter(client, cand, _FixedSearchQuery(msg), reply_msg, True,
                                     (key, cand, files, offset, total))
                return True
        return False

    async def advantage_spell_chok(client, name, msg, reply_msg, vj_search):
        import urllib.parse
        mv_id = msg.id
        mv_rqst = name
        reqstr1 = msg.from_user.id if msg.from_user else 0
        if msg.from_user:
            reqstr_id = msg.from_user.id
            reqstr_mention = msg.from_user.mention
        else:
            reqstr_id = 0
            reqstr_mention = "Anonymous"

        reqst_gle = urllib.parse.quote_plus(mv_rqst)
        google_button = pf.InlineKeyboardButton(
            "Gᴏᴏɢʟᴇ", url=f"https://www.google.com/search?q={reqst_gle}", style=pf.enums.ButtonStyle.DANGER)

        async def _show_not_found():
            try:
                await reply_msg.edit_text(
                    text=pf.script.I_CUDNT.format(mv_rqst),
                    reply_markup=pf.InlineKeyboardMarkup([[google_button]]))
                return True
            except Exception as e:
                pf.logger.exception(e)
                return False

        # ── 1) OUR OWN LIBRARY FIRST ─────────────────────────────────────────
        # Everything it can suggest is a real, in-stock title. It normally answers in a few
        # milliseconds; only if it needs longer (title list still loading) "not found" is shown first,
        # so the user is never left waiting on "Searching...".
        local_task = asyncio.ensure_future(_resolve(mv_rqst))
        not_found_shown = False
        done, _pending = await asyncio.wait({local_task}, timeout=LOCAL_SPELL_WAIT)
        if not done:
            not_found_shown = await _show_not_found()
        try:
            res = await asyncio.wait_for(asyncio.shield(local_task), timeout=12)
        except asyncio.TimeoutError:
            res = None
        except Exception as e:
            pf.logger.exception(e)
            res = None

        # A clear typo of one title: search the corrected name and show the results right away.
        if res and res.autofix:
            try:
                if await _show_autocorrected(client, msg, reply_msg, res):
                    return
            except Exception as e:
                pf.logger.exception(e)

        labels = []
        if res and res.suggestions:
            labels = [label for label, _search, _score in res.suggestions]

        # ── 2) Nothing close in the library: the external poster / TMDB lookup (helps to get the
        #       spelling right for a /request even for a movie that is not uploaded yet) ─────────
        if not labels:
            if not not_found_shown:
                not_found_shown = await _show_not_found()
            try:
                movies = await asyncio.wait_for(pf.get_poster(mv_rqst, bulk=True), timeout=8)
            except asyncio.TimeoutError:
                movies = None
            except Exception as e:
                pf.logger.exception(e)
                movies = None
            seen = set()
            for movie in (movies or []):
                title = (movie.get('title') or '').strip()
                year = movie.get('year')
                if not title:
                    continue
                label = f"{title} ({year})" if year else title
                if label.lower() in seen:
                    continue
                seen.add(label.lower())
                labels.append(label)
                if len(labels) >= 5:
                    break

        if labels:
            try:
                pf.SPELL_CHECK[mv_id] = labels
                btn = [[pf.InlineKeyboardButton(text=t.strip(), callback_data=f"spol#{reqstr1}#{k}")]
                       for k, t in enumerate(labels)]
                btn.append([google_button])
                btn.append([pf.InlineKeyboardButton(text="Close", callback_data=f'spol#{reqstr1}#close_spellcheck')])
                spell_check_del = await reply_msg.edit_text(
                    text=pf.script.CUDNT_FND.format(mv_rqst),
                    reply_markup=pf.InlineKeyboardMarkup(btn))
                # Suggestion messages always clean themselves up after 30s.
                await asyncio.sleep(30)
                try:
                    await spell_check_del.delete()
                except Exception:
                    pass
                pf.SPELL_CHECK.pop(mv_id, None)
                return
            except Exception as e:
                pf.logger.exception(e)

        # ── 3) Truly nothing anywhere: the not-found message with the Google button stays ─────
        if pf.NO_RESULTS_MSG:
            try:
                await client.send_message(chat_id=pf.LOG_CHANNEL,
                                          text=(pf.script.NORSLTS.format(reqstr_id, reqstr_mention, mv_rqst)))
            except Exception as e:
                pf.logger.exception(e)
        if not not_found_shown:
            await _show_not_found()
        await asyncio.sleep(30)
        try:
            await reply_msg.delete()
        except Exception:
            pass

    # ------------------------------------------------------------------
    pf.filter_and_rank = filter_and_rank
    pf.get_cached_season_files = get_cached_season_files
    pf.get_ranked_page = get_ranked_page
    pf.advantage_spell_chok = advantage_spell_chok
    pf._SMART_SEARCH_ON = True
    print("[smart-search] installed: prefix-first ranking, channel-name detection, typo correction")


def _find_pm_filter():
    mod = sys.modules.get("plugins.pm_filter")
    if mod is None:
        mod = importlib.import_module("plugins.pm_filter")
    return mod


try:
    _install(_find_pm_filter())
except Exception as _e:                      # never stop the bot because of this file
    logger.warning("smart search upgrade NOT installed: %s", _e)
    print(f"[smart-search] NOT installed: {_e}")
