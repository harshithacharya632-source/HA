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
   "related" files never leak into them.  When the search is exactly the name of a series
   ("From"), the season list shows only that series - not "Notes from the Last Row" or an episode
   called "From The Ashes" of some other show.
5. The EXACT title comes first ("From" before "From Friend to Fiance"), newest first inside each group.
6. A first page that would only hold junk (the quick list found no real match) waits for the full
   list instead, so page 1 is never garbage and "1/126" does not turn into "2/2" on NEXT.

7. SERIES NAME ONLY.  When the search is exactly the name of a series ("From") and that series is in the
   library, ONLY its files are listed - "From Friend to Fiance", "From Love S01" ... are shown only when the
   series itself is not available.  (A title word like "from" used to be mistaken for a channel name, so
   "From.2022.S01E01" was not recognised as exactly "From".)

8. LOOSE SEARCHES ("o m").  When the quick list holds only junk, the files whose title STARTS with the
   search are looked up directly in every file database (a couple of seconds, shared by everyone who
   searches the same) instead of waiting 10+ seconds for the full list and showing junk first.

Settings (all optional, Koyeb environment variables)
    PREFIX_SCAN_LIMIT=3000     files read per database by that direct lookup (0 = switch rule 8 off)
    PREFIX_MAX_MS=8000         milliseconds the direct lookup may take per database
    SERIES_EXACT_ONLY=0        switch rule 7 off (exact series first, but the longer titles stay in the list)
    EXACT_POOL_WAIT=5          seconds page 1 may wait for the full list to find the exact series (0 = never wait)
    SEARCH_TAGS=piro,tamilmv   channel names to always ignore at the start of a file name
    SPELL_AUTOFIX=0            never auto-correct, only show the "did you mean" buttons
    SPELL_LIBRARY_LIMIT=40000  newest files read from EACH file database for the title list
    JUNK_POOL_WAIT=10          seconds page 1 may wait for the full list when the quick list is junk only
                               (0 = never wait, show the quick list as before)
    LIVE_SPELL_LIMIT=4000      files read per database by the direct title lookup that runs when the title
                               list (SPELL_LIBRARY_LIMIT) has nothing close - finds OLD titles that are not
                               in the list (0 = switch it off)
    LIVE_SPELL_MAX_MS=4000     milliseconds that direct lookup may take per database

This file never raises while loading: if pm_filter.py is not what it expects, a warning is logged and
the bot keeps working exactly as before.  The matching logic is in smart_search.py.
"""
import asyncio
import importlib
import logging
import os
import re
import sys
from datetime import datetime
from types import SimpleNamespace

from utils import run_in_background, expire_later

logger = logging.getLogger(__name__)

LIB_TTL = 3600                                                    # reload the title list every hour
LIB_LIMIT = int(os.environ.get("SPELL_LIBRARY_LIMIT", 40000))     # newest files read from EACH file database
LOCAL_SPELL_WAIT = 1.2      # seconds the title lookup may take before "not found" is shown first
JUNK_POOL_WAIT = float(os.environ.get("JUNK_POOL_WAIT", 10))   # see get_display_ranked_files() below
SERIES_EXACT_ONLY = os.environ.get("SERIES_EXACT_ONLY", "1").strip().lower() not in ("0", "false", "no", "off")
PREFIX_SCAN_LIMIT = int(os.environ.get("PREFIX_SCAN_LIMIT", 3000))   # files read per database by the direct lookup (0 = off)
PREFIX_MAX_MS = int(os.environ.get("PREFIX_MAX_MS", 8000))       # time the direct lookup may take per database
PREFIX_TTL = 600                                                  # same search by anyone: reuse the answer for 10 minutes
EXACT_POOL_WAIT = float(os.environ.get("EXACT_POOL_WAIT", 5))   # seconds page 1 may wait for the full list to find the exact series
LIVE_SPELL_LIMIT = int(os.environ.get("LIVE_SPELL_LIMIT", 4000))     # files read per database by the direct title lookup (0 = off)
LIVE_SPELL_MAX_MS = int(os.environ.get("LIVE_SPELL_MAX_MS", 4000))   # time that lookup may take per database
LIVE_TTL = 600                                                        # same misspelling by anyone: reuse the answer for 10 minutes


def pattern_words(search):
    from smart_search import make_query
    return make_query(search).core


def _install(pf):
    """Upgrade the loaded pm_filter module `pf` (idempotent)."""
    if getattr(pf, "_SMART_SEARCH_ON", False):
        return
    for need in ("filter_and_rank", "get_cached_season_files", "get_ranked_page", "advantage_spell_chok",
                 "auto_filter", "_normalize_season_episode", "file_cols", "DB_EXECUTOR", "added_ts",
                 "order_hd_first", "script", "SPELL_CHECK", "get_display_ranked_files",
                 "_SEASON_INFLIGHT", "_fresh_full_pool", "is_generic_query", "extract_season"):
        if not hasattr(pf, need):
            raise RuntimeError(f"pm_filter has no '{need}' - search upgrade not installed")

    from smart_search import LibraryIndex, exact_flags, learn, rank_tiers, set_tags, prefix_regex, make_query
    from smart_search import _analyze

    def _analyze_title(name):
        ct, te, _ = _analyze(name)
        return ct[:te]

    # ------------------------------------------------------------------
    #  1) RANKING:  prefix first, related after
    # ------------------------------------------------------------------
    def filter_and_rank(files, search):
        """tier 0 = title starts with the search (channel names in front do not matter),
        tier 1 = starts 1-3 words in, tier 2 = inside the title (related),
        tier 3 = only in the junk after the title (listed only if nothing better exists).
        Newest first inside a tier, HD before HDTC / PreDVD."""
        names = [f.get("file_name") or "" for f in files]
        tiers = rank_tiers(names, search)
        exact = exact_flags(names, search)
        buckets = ([], [], [], [])
        for f, t, e in zip(files, tiers, exact):
            f["_tier"] = t
            f["_exact"] = e
            buckets[t].append(f)
        keep = buckets[:3] if (buckets[0] or buckets[1] or buckets[2]) else buckets[3:]
        if SERIES_EXACT_ONLY and any(f.get("_exact") and pf.extract_season(f.get("file_name") or "")
                                     for f in buckets[0]):
            # The search is exactly the name of a series ("From"): list only that title. Longer titles
            # that merely start with it ("From Friend to Fiance", "From Love S01") are shown only
            # when the series itself is not in the library.
            keep = [[f for f in buckets[0] if f.get("_exact")]]
        out = []
        for bucket in keep:
            bucket.sort(key=lambda f: -pf.added_ts(f))        # newest first (stable)
            bucket.sort(key=lambda f: 0 if f.get("_exact") else 1)   # the exact title ("From") before "From Friend to Fiance"
            out.extend(pf.order_hd_first(bucket))
        return out

    def _prefix_tier_only(files):
        """Season / episode / quality screens: only files whose title STARTS with the search.
        If there are none, the whole list is used so those screens are never empty."""
        if not files:
            return files
        # The search is exactly the name of a series that has season files ("From" -> From S04E01):
        # use only that series. Other titles that merely contain the word ("Notes from the Last
        # Row S01") must not add their seasons to the Series list.
        series = [f for f in files
                  if f.get("_exact") and f.get("_tier", 0) == 0 and pf.extract_season(f.get("file_name") or "")]
        if series:
            return [f for f in files if f.get("_exact") and f.get("_tier", 0) == 0]
        try:        # no exact series found: log the series names that WILL be listed (Koyeb logs)
            stems = {}
            for f in files:
                n = f.get("file_name") or ""
                if f.get("_tier", 0) <= 1 and pf.extract_season(n):
                    stems[" ".join(_analyze_title(n))] = stems.get(" ".join(_analyze_title(n)), 0) + 1
            if len(stems) > 1:
                print(f"[smart-search] series list: no exact series title; mixing {len(stems)} titles: "
                      f"{sorted(stems.items(), key=lambda x: -x[1])[:8]}")
        except Exception:
            pass
        kept = [f for f in files if f.get("_tier", 0) <= 1]
        return kept or files

    orig_cached = pf.get_cached_season_files

    async def get_cached_season_files(chat_id, key, search):
        return _prefix_tier_only(await orig_cached(chat_id, key, search))

    # ------------------------------------------------------------------
    #  2) TITLE LIST of the library (for typo correction + channel names)
    # ------------------------------------------------------------------
    LIB = {"index": None, "ts": 0.0, "task": None, "forced": 0.0}

    def _fetch_names_one(collection, limit):
        names = []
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
        # all databases at the same time: after a restart the list used to take (databases x seconds)
        parts = await asyncio.gather(*[loop.run_in_executor(pf.DB_EXECUTOR, _fetch_names_one, c, LIB_LIMIT)
                                       for c in pf.file_cols])
        names = [n for part in parts for n in part]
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
        # Nothing close in the list is NOT answered by re-reading every file name of every database
        # while the user waits (that took 15+ seconds with 3 databases and was the "no result ... and
        # then, much later, the movie" delay). A title that is missing from the list - uploaded a
        # minute ago, or older than the newest SPELL_LIBRARY_LIMIT files - is found by the direct
        # lookup that follows (about a second); the list itself is renewed every hour.
        return await loop.run_in_executor(None, idx.resolve, query)

    orig_display = pf.get_display_ranked_files

    # ---- direct "starts with" lookup, for searches the quick list answers with junk only ----------
    PFX = {"q": {}, "k": {}}          # normalised search -> (time, files)   /   result key -> files

    def _prefix_scan(rx, limit):
        """Blocking: files whose name starts with the search, from EVERY file database."""
        out = []
        for collection in pf.file_cols:
            try:
                cur = (collection.find({"file_name": rx}).sort("_id", -1).limit(limit).max_time_ms(PREFIX_MAX_MS))
                out.extend(cur)
            except Exception as e:
                print(f"[smart-search] prefix lookup skipped on {getattr(collection, 'full_name', collection)}: {e}")
        return out

    async def _prefix_pool(search):
        """Ranked list of the files whose title starts with `search`, or [] (nothing / too loose / failed)."""
        if PREFIX_SCAN_LIMIT <= 0:
            return []
        pattern = prefix_regex(search)
        if not pattern:
            return []
        norm = " ".join(pattern_words(search))
        hit = PFX["q"].get(norm)
        now = datetime.now().timestamp()
        if hit and now - hit[0] < PREFIX_TTL:
            return hit[1]
        loop = asyncio.get_running_loop()
        try:
            rx = re.compile(pattern, flags=re.IGNORECASE)
            raw = await asyncio.wait_for(loop.run_in_executor(pf.DB_EXECUTOR, _prefix_scan, rx, PREFIX_SCAN_LIMIT),
                                         timeout=PREFIX_MAX_MS / 1000 + 2)
        except Exception as e:
            print(f"[smart-search] prefix lookup failed for '{search}': {e!r}")
            return []
        if not raw:
            ranked = []
        else:
            raw.sort(key=lambda f: -pf.added_ts(f))
            ranked = await asyncio.to_thread(pf.filter_and_rank, raw, search)
            if not any(f.get("_tier", 0) < 3 for f in ranked):
                ranked = []
        PFX["q"][norm] = (now, ranked)
        if len(PFX["q"]) > 200:
            for k in sorted(PFX["q"], key=lambda x: PFX["q"][x][0])[:100]:
                PFX["q"].pop(k, None)
        print(f"[smart-search] prefix lookup '{search}': {len(raw)} raw -> {len(ranked)} listed")
        return ranked

    async def get_display_ranked_files(chat_id, key, search, pool_size=pf.DISPLAY_POOL_SIZE, wait=pf.FULL_POOL_WAIT):
        """The quick list only looks at the newest ~500 raw matches per database. For a loose search
        (\"o m\" matches every file with an o ... .mkv) those hold nothing but junk (tier 3) while the
        real matches are older: page 1 showed ~1000 junk files (\"1/112\"), and NEXT - which waits for
        the full list - suddenly showed the real, tiny list (\"2/2\"), and the search took 12 seconds.
        When the quick list has no real match, the files that START with the search are looked up
        directly (a couple of seconds); only if that finds nothing the full list is waited for."""
        pinned = PFX["k"].get(key)
        if pinned is not None:                              # page 1 already used the direct lookup
            return pinned
        files = await orig_display(chat_id, key, search, pool_size=pool_size, wait=wait)
        if not files or JUNK_POOL_WAIT <= 0 or pf.is_generic_query(search):
            return files
        if pf._fresh_full_pool(key) is not None:
            return files                                   # this IS the full list
        if any(f.get("_tier", 0) < 3 for f in files):
            # The quick list has real matches - but a short common word ("from") matches hundreds of
            # files and the quick list only holds the newest 500, so the series called exactly that
            # may be older and missing. Wait (briefly) for the full list to find it.
            if (EXACT_POOL_WAIT > 0 and SERIES_EXACT_ONLY and len(files) >= 100
                    and not any(f.get("_exact") for f in files)):
                task = pf._SEASON_INFLIGHT.get(key)
                if task is not None:
                    await asyncio.wait({task}, timeout=EXACT_POOL_WAIT)
                    full = pf._fresh_full_pool(key)
                    if full:
                        return full
            return files
        # Quick list = junk only.
        direct = await _prefix_pool(search)
        if direct:
            PFX["k"][key] = direct
            if len(PFX["k"]) > 150:
                for k in list(PFX["k"])[:50]:
                    PFX["k"].pop(k, None)
            return direct
        task = pf._SEASON_INFLIGHT.get(key)
        if task is not None:
            await asyncio.wait({task}, timeout=JUNK_POOL_WAIT)
            full = pf._fresh_full_pool(key)
            if full:
                return full
        return files

    orig_page = pf.get_ranked_page

    async def get_ranked_page(*args, **kwargs):
        _prewarm()                          # title list: loaded once in the background, then hourly
        return await orig_page(*args, **kwargs)

    # ------------------------------------------------------------------
    #  2b) OLD TITLES: the title list above only holds the newest SPELL_LIBRARY_LIMIT files of each
    #      database, so a series uploaded long ago ("House of the Dragon") is not in it and its
    #      misspelling got no suggestion. When the list has nothing close, the files that contain the
    #      words the user typed are read from the database and the same typo resolver runs on them.
    # ------------------------------------------------------------------
    LIVE = {}                            # normalised search -> (time, Resolution or None)
    _ALPHA = "abcdefghijklmnopqrstuvwxyz"
    _H_AFTER = frozenset("bcdgjkpst")    # Indian spellings add / drop an "h" after these: dh bh gh jh kh ph sh th ch

    def _spellings(word):
        """The typed word + every spelling ONE typo away (missing / extra / wrong letter, two letters
        swapped) + its "h" spellings (durandar -> dhurandhar). The text index only knows whole words, so
        these are the words it is asked for: 'dhurandar' is in no file name, 'dhurandhar' is."""
        out = {word}
        if not word.isalpha() or len(word) < 5:
            return out
        n = len(word)
        for i in range(n + 1):
            for c in _ALPHA:
                out.add(word[:i] + c + word[i:])                       # extra letter
        for i in range(n):
            out.add(word[:i] + word[i + 1:])                           # missing letter
            for c in _ALPHA:
                if c != word[i]:
                    out.add(word[:i] + c + word[i + 1:])               # wrong letter
            if i + 1 < n:
                out.add(word[:i] + word[i + 1] + word[i] + word[i + 2:])   # two letters swapped
        spots = [i for i, c in enumerate(word) if c in _H_AFTER][:5]
        for mask in range(1, 1 << len(spots)):                         # every combination of h added / dropped
            w = word
            for bit, i in reversed(list(enumerate(spots))):
                if mask >> bit & 1:
                    w = w[:i + 1] + w[i + 2:] if w[i + 1:i + 2] == "h" else w[:i + 1] + "h" + w[i + 1:]
            out.add(w)
            for i, c in enumerate(w):                                  # ... and one vowel mixed up on top of that
                if c in "aeiou":
                    for v in "aeiou":
                        if v != c:
                            out.add(w[:i] + v + w[i + 1:])
        return {w for w in out if len(w) >= 3}

    def _live_query(collection, search):
        try:
            cur = (collection.find({"$text": {"$search": search}}, {"file_name": 1})
                   .sort("_id", -1).limit(LIVE_SPELL_LIMIT).max_time_ms(LIVE_SPELL_MAX_MS))
            return [d["file_name"] for d in cur if d.get("file_name")]
        except Exception as e:                     # no text index / slow / unreachable: skip this one
            print(f"[smart-search] direct title lookup skipped on {getattr(collection, 'full_name', collection)}: {e}")
            return []

    async def _live_resolve(query):
        """Resolution found by reading the library directly, or None."""
        if LIVE_SPELL_LIMIT <= 0:
            return None
        from smart_search import split_query, get_tags
        try:
            skip = importlib.import_module("database.ia_filterdb")._TEXT_STOPWORDS
        except Exception:
            skip = frozenset()
        title_raw, _suffix = split_query(query)
        words = []
        for t in title_raw:
            w = t.replace("'", "")
            if len(w) >= 3 and w.isalnum() and w not in skip and w not in words:
                words.append(w)
        words = sorted(words, key=len, reverse=True)[:3]           # the 3 longest words say the most
        if not words:
            return None
        norm = " ".join(words)
        now = datetime.now().timestamp()
        hit = LIVE.get(norm)
        if hit and now - hit[0] < LIVE_TTL:
            return hit[1]
        loop = asyncio.get_running_loop()
        res = None
        try:
            # One lookup per typed word (and per database, all at the same time): a title with one
            # misspelled word is found through the words that are right AND through the spellings of
            # the wrong one.
            jobs = [loop.run_in_executor(pf.DB_EXECUTOR, _live_query, c, " ".join(sorted(_spellings(w))))
                    for w in words for c in pf.file_cols]
            parts = await asyncio.wait_for(asyncio.gather(*jobs, return_exceptions=True),
                                           timeout=LIVE_SPELL_MAX_MS / 1000 + 3)
            names = [n for part in parts if isinstance(part, list) for n in part]
            if names:
                tags = get_tags()
                index = await loop.run_in_executor(None, LibraryIndex, names, tags)
                res = await loop.run_in_executor(None, index.resolve, query)
            print(f"[smart-search] direct title lookup '{query}': {len(names)} files read -> "
                  f"autofix={getattr(res, 'autofix', None)!r}, "
                  f"suggestions={[x[1] for x in (getattr(res, 'suggestions', None) or [])]}")
        except Exception as e:
            print(f"[smart-search] direct title lookup failed for '{query}': {e!r}")
            return None
        LIVE[norm] = (now, res or None)
        if len(LIVE) > 200:
            for k in sorted(LIVE, key=lambda x: LIVE[x][0])[:100]:
                LIVE.pop(k, None)
        return res or None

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
        # Title list still loading (the first minute after a restart): it can need 10-30 seconds, so the
        # direct database lookup (about a second) runs AT THE SAME TIME and the first useful answer wins.
        live_task = asyncio.ensure_future(_live_resolve(mv_rqst)) if LIB["index"] is None else None
        not_found_shown = False
        done, _pending = await asyncio.wait({local_task}, timeout=LOCAL_SPELL_WAIT)
        if not done:
            not_found_shown = await _show_not_found()
        res = None
        if live_task is not None:
            waiting = {local_task, live_task}
            deadline = asyncio.get_running_loop().time() + 12
            while waiting and res is None:
                left = deadline - asyncio.get_running_loop().time()
                if left <= 0:
                    break
                finished, waiting = await asyncio.wait(waiting, timeout=left, return_when=asyncio.FIRST_COMPLETED)
                if not finished:
                    break
                for t in finished:
                    try:
                        r = t.result()
                    except Exception as e:
                        pf.logger.exception(e)
                        continue
                    if r and (r.autofix or r.suggestions):
                        res = r
                        break
        else:
            try:
                res = await asyncio.wait_for(asyncio.shield(local_task), timeout=12)
            except asyncio.TimeoutError:
                res = None
            except Exception as e:
                pf.logger.exception(e)
                res = None

        try:
            lib = LIB["index"]
            print(f"[smart-search] spell '{mv_rqst}': library={len(lib) if lib is not None else 'NOT LOADED'} titles, "
                  f"autofix={getattr(res, 'autofix', None)!r}, "
                  f"suggestions={[x[1] for x in (getattr(res, 'suggestions', None) or [])]}")
        except Exception:
            pass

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

        # Nothing close in the title list: it only knows the newest files, so look for an OLDER title
        # in the database itself ("house of dragan" -> House of the Dragon).
        if not labels:
            if live_task is None:
                live_task = asyncio.ensure_future(_live_resolve(mv_rqst))
            done, _pending = await asyncio.wait({live_task}, timeout=2.5)
            if not done and not not_found_shown:
                not_found_shown = await _show_not_found()
            try:
                live = await asyncio.wait_for(asyncio.shield(live_task), timeout=LIVE_SPELL_MAX_MS / 1000 + 4)
            except Exception as e:
                pf.logger.exception(e)
                live = None
            if live and live.autofix:
                try:
                    if await _show_autocorrected(client, msg, reply_msg, live):
                        return
                except Exception as e:
                    pf.logger.exception(e)
            if live and live.suggestions:
                labels = [label for label, _search, _score in live.suggestions]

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
                # Suggestion messages always clean themselves up after 30s - in the BACKGROUND
                # (SPEED FIX: waiting here kept a Pyrogram worker busy for 30 s per "not found").
                async def _drop_suggestions(m=spell_check_del, key=mv_id):
                    await asyncio.sleep(30)
                    try:
                        await m.delete()
                    except Exception:
                        pass
                    pf.SPELL_CHECK.pop(key, None)
                run_in_background(_drop_suggestions())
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
        expire_later(30, [reply_msg])   # SPEED FIX: background, the worker is free at once

    # ------------------------------------------------------------------
    pf.filter_and_rank = filter_and_rank
    pf.get_display_ranked_files = get_display_ranked_files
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
