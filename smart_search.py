# smart_search.py
# ---------------------------------------------------------------------
# Goflix smarter search. Pure Python: no Telegram / MongoDB imports, so it is
# easy to test and cannot break the bot's startup.
#
#  1) RANKING (prefix first, channel tags understood)
#       tier 0  the title STARTS with what the user typed
#               - also when the file begins with ANY channel / site / group name:
#                 "[piro] kantara", "Tamil Blasters kantara", "www 1tamilmv cc kantara"
#                 (recognised because the same title also exists without the name)
#               - also "The Mentalist" for "mentalist", "spider-man" for "spiderman"
#       tier 1  the typed name starts 1-3 words in, not seen anywhere without those words
#       tier 2  the typed name appears inside the title part ("related")
#       tier 3  it only appears in the junk after the title (shown only when
#               nothing better exists)
#
#  2) TYPO RESOLVER (LibraryIndex)
#       Learns every title that really exists in the library and finds the
#       closest one for a misspelled search: transposed / missing / extra
#       letters, Indian spelling variants (kanthara = kantara, dhurandar =
#       dhurandhar, baahubali = bahubali), glued or split words
#       (spiderman / spider man, pushpa2), half-typed names, extra words.
#       Result = either ONE confident correction (search it directly) or a
#       ranked "did you mean" list. Every suggestion is a title that is
#       guaranteed to exist in the library.
#
# Optional Koyeb env vars:
#   SEARCH_TAGS=piro,tamilmv,gofix   channel / group names to always ignore at the start
#   SPELL_AUTOFIX=0                  only show "did you mean" buttons, never auto-correct
# ---------------------------------------------------------------------
import os
import re
import unicodedata
from collections import Counter, defaultdict

AUTOFIX_ON = os.environ.get("SPELL_AUTOFIX", "1").strip().lower() not in ("0", "false", "no", "off")
ENV_TAGS = {re.sub(r"[^a-z0-9]+", "", t.lower()) for t in os.environ.get("SEARCH_TAGS", "").split(",")} - {""}

# ======================================================================
#  TEXT HELPERS
# ======================================================================
_BRACKET_RE = re.compile(r"[\[\(\{][^\]\)\}]*[\]\)\}]")
_TOKEN_RE = re.compile(r"[a-z0-9]+(?:'[a-z0-9]+)*")
_YEAR_RE = re.compile(r"^(?:19|20)\d{2}$")
_SE_RE = re.compile(r"^(?:s\d{1,2}(?:e|ep)\d{1,3}|ep\d{1,3}|s\d{1,2}|e\d{1,3})$")

# Same words the old clean_name()/STRIP_RE removed before comparing names.
_STRIP_WORDS = frozenset("""
720p 1080p 480p 2160p 4k hdrip webrip bluray hdtv mkv mp4 avi
hindi tamil english telugu malayalam kannada chinese mandarin cantonese japanese
gujarati marathi bengali bangla urdu tulu dubbed multi esub
x264 x265 hevc avc aac dd5 dolby atmos hdr sdr web dl rip
season episode complete batch pack combined
""".split())

# Words that mark the END of the title part of a file name.
_STOP_EXTRA = frozenset("""
hd fhd uhd sd hq org dual audio esubs subs sub movie movies download full print uncut proper
extended remastered unrated imax repack hdtc predvd hdcam camrip dvdrip bdrip brrip dvdscr webdl
10bit 8bit h264 h265 av1 ac3 eac3 ddp ddp5 dts 264 265 amzn nf dsnp zee5
""".split())

_ARTICLES = frozenset(("the", "a", "an"))
_TLDS = frozenset("""
com net org xyz cc in me vip ws co to tv pro biz info site club one live lol mov uno art rest cam
fun wiki click pw life top icu ink lat bar bid sbs cyou cfd bz mx uk us ru eu download movie movies
fm gg la ac cx link
""".split())

# Never learned as a channel tag, whatever the data says.
_NEVER_TAGS = _ARTICLES | frozenset("""
my mr mrs ms dr sir lord king queen super mega big little new old last first one two three
love dark black white red blue green star
from of in on at to for with and by vs as is it its into over under after before out up down
""".split())


def _tokens(text):
    """Lower-case word list. Brackets and everything inside them are dropped
    (same as the old STRIP_RE). Apostrophes stay inside a word (ocean's)."""
    if not text:
        return []
    s = text if text.isascii() else unicodedata.normalize("NFKD", text)
    s = _BRACKET_RE.sub(" ", s).lower().replace("\u2019", "'").replace("\u2018", "'")
    return _TOKEN_RE.findall(s)


def _norm(tok):
    return tok.replace("'", "") if "'" in tok else tok


def _is_strip(tok):
    return tok in _STRIP_WORDS or bool(_SE_RE.match(tok))


def _is_stop(tok):
    return tok in _STRIP_WORDS or tok in _STOP_EXTRA or bool(_SE_RE.match(tok))


# ======================================================================
#  CHANNEL / SITE TAGS
# ======================================================================
_TAGS = set(ENV_TAGS)
_BARE = set()          # the whole title of every file in the library, as a tuple of words


def set_tags(tags, bare=None):
    """Replace the known channel tags (and, optionally, the library's title starts)."""
    global _TAGS, _BARE
    _TAGS = set(tags) | ENV_TAGS
    if bare is not None:
        _BARE = bare


def get_tags():
    return _TAGS


def _lead_skip(ct, tags):
    """How many leading words are NOT part of the title: www.site.xyz, known channel tags."""
    i, n = 0, len(ct)
    while i < n:
        t = ct[i]
        if t in ("www", "http", "https"):
            j = i + 1
            while j < n and j - i <= 4:
                if ct[j] in _TLDS:
                    j += 1
                    break
                j += 1
            i = j
            continue
        if t in tags:
            i += 1
            continue
        break
    return i if i < n else 0


def _analyze(name):
    """-> (core words, title_end, raw words)
    core      = words of the file name without quality / language / season-episode words
    title_end = index in `core` where the title part ends (year / quality / codec ... starts)
    raw       = same list but with apostrophes kept (used for display / searching)"""
    raw = []
    ct = []
    title_end = None
    for t in _tokens(name):
        if _is_strip(t):
            if title_end is None and ct:
                title_end = len(ct)
            continue
        n = _norm(t)
        if title_end is None and ct:
            if _YEAR_RE.match(n) or n in _STOP_EXTRA:
                title_end = len(ct)
        ct.append(n)
        raw.append(t)
    if title_end is None:
        title_end = len(ct)
    return ct, title_end, raw


_TITLE_KEY_WORDS = 6      # how many words of a title are compared when looking for "the same title"


def learn(names, min_files=6, min_followers=5, min_evidence=2, evidence_ratio=0.10):
    """Read the library once -> (channel tags, titles).  `titles` = the whole title of every
    file in the library (as a tuple of words) - see rank_tiers() for what it is used for.

    Channel tags: a word is learned as a tag only when it starts several files followed by
    several different titles AND the same title also exists WITHOUT that word (so "Black
    Panther" is never mistaken for a tag, but a channel name in front of "kantara" is).
    Tags that are too rare to learn are still handled while ranking (see rank_tiers)."""
    first = Counter()
    followers = defaultdict(set)
    bare = set()          # first two words of every file (only used below, to learn channel names)
    titles = set()        # the whole title of every file - returned, used by rank_tiers()
    rows = []
    for name in names:
        ct, te, _ = _analyze(name)
        i = _lead_skip(ct, ())
        rest = ct[i:]
        if not rest:
            continue
        if te > i:
            titles.add(tuple(ct[i:te][:_TITLE_KEY_WORDS]))
        bare.add(tuple(rest[:2]))
        if len(rest) < 2:
            continue
        first[rest[0]] += 1
        followers[rest[0]].add(rest[1])
        if len(rest) >= 3:
            rows.append(rest)
    cands = {t for t, c in first.items()
             if c >= min_files and len(followers[t]) >= min_followers
             and 2 <= len(t) <= 20 and not t.isdigit() and t not in _NEVER_TAGS}
    learned = set()
    if cands:
        evidence = Counter()
        for rest in rows:
            t0 = rest[0]
            if t0 in cands and tuple(rest[1:3]) in bare:
                evidence[t0] += 1
        learned = {t for t in cands
                   if evidence[t] >= min_evidence and evidence[t] / first[t] >= evidence_ratio}
    return learned | ENV_TAGS, titles


def learn_tags(names, **kw):
    return learn(names, **kw)[0]


# ======================================================================
#  RANKING:  which tier is a file for the typed search?
# ======================================================================
class Query:
    __slots__ = ("core", "glued")

    def __init__(self, core):
        self.core = core
        self.glued = "".join(core)


def make_query(search):
    core = [t for t in (_norm(x) for x in _tokens(search)) if not _is_strip(t)]
    return Query(core)


def _prefix_at(ct, k, core):
    m = len(core)
    if k + m > len(ct):
        return False
    for i in range(m - 1):
        if ct[k + i] != core[i]:
            return False
    return ct[k + m - 1].startswith(core[-1])


def _exact_pos(ct, lead, core, glued):
    """Word index where the title STARTS with the search, or -1."""
    if _prefix_at(ct, 0, core):
        return 0
    if lead and _prefix_at(ct, lead, core):
        return lead
    if ct[0] in _ARTICLES and _prefix_at(ct, 1, core):
        return 1
    if lead and lead < len(ct) and ct[lead] in _ARTICLES and _prefix_at(ct, lead + 1, core):
        return lead + 1
    if len(glued) >= 3:                       # spider-man / spiderman, s.w.a.t / swat
        if "".join(ct).startswith(glued):
            return 0
        if lead and "".join(ct[lead:]).startswith(glued):
            return lead
    return -1


def rank_tiers(names, search):
    """Tier of every file name for this search (same order as `names`):

      0  the title starts with the search. Also when the name begins with ANY channel / site /
         group tag: the tag is recognised because the same title also exists as a plain file
         (in this very result list or in the library) - so it works for every channel name,
         not only the ones the bot has learned.
      1  the search starts 1-3 words in, but that title is not seen anywhere without the words
         in front of it
      2  the search appears inside the title part (related)
      3  it only appears in the junk after the title"""
    q = search if isinstance(search, Query) else make_query(search)
    n = len(names)
    if not q.core:
        return [0] * n
    core, glued, tags = q.core, q.glued, _TAGS
    tiers = [None] * n
    parsed = [None] * n
    evid = set()                              # whole titles of the plain (untagged) matches
    for i, nm in enumerate(names):
        ct, te, _ = _analyze(nm)
        parsed[i] = (ct, te)
        if not ct:
            tiers[i] = 3
            continue
        pos = _exact_pos(ct, _lead_skip(ct, tags), core, glued)
        if pos >= 0:
            tiers[i] = 0
            if te > pos:
                evid.add(tuple(ct[pos:te][:_TITLE_KEY_WORDS]))
    for i in range(n):
        if tiers[i] is not None:
            continue
        ct, te = parsed[i]
        tier = 3
        for k in (1, 2, 3):                   # words in front of the title: a channel name?
            if k >= len(ct) or ct[k - 1] in _ARTICLES or ct[k - 1].isdigit():
                break
            if _prefix_at(ct, k, core):
                if k < te:
                    # The words in front only count as a channel / site name when the WHOLE title
                    # that follows them also exists without them ("Tamil Blasters Kantara 2022"
                    # next to "Kantara 2022"). Two words were not enough: "Notes FROM THE Last
                    # Row" was taken for a "From The ..." title just because some other file
                    # starts with "From The", and episode names ("Tulsa King S01E06 From The
                    # Ashes") were taken for titles starting with "From".
                    key = tuple(ct[k:te][:_TITLE_KEY_WORDS])
                    tier = 0 if (key in evid or key in _BARE) else 1
                break
        if tier == 3:
            for m in range(1, te):
                if _prefix_at(ct, m, core):
                    tier = 2
                    break
        tiers[i] = tier
    return tiers


# Words some uploaders put between the series name and the season marker:
# "From TV Series S01E01", "From Complete Series S01". They are not part of the title.
_SERIES_NOISE = frozenset("tv series show shows tvseries webseries web".split())


def _is_exact_title(words, core, glued):
    """words = title words of one file (leading articles removed)."""
    while words and words[0] in _ARTICLES:
        words = words[1:]
    if not words:
        return False
    if words == core or (len(glued) >= 3 and "".join(words) == glued):
        return True
    trimmed = [w for w in words if w not in _SERIES_NOISE]      # "from tv series" -> "from"
    return bool(trimmed) and trimmed != words and (
        trimmed == core or (len(glued) >= 3 and "".join(trimmed) == glued))


def exact_flags(names, search):
    """True for every file whose TITLE is exactly what was typed (\"From S04E01\" for \"from\"),
    False for longer titles (\"From Friend to Fiance\"). Used to list the exact title first.

    Also exact: \"From TV Series S01E01\" (noise words after the title) and a file with an UNKNOWN
    channel name in front (\"SomeChannel From S01E01\") when the plain title also exists."""
    q = search if isinstance(search, Query) else make_query(search)
    core = [t for t in q.core if t not in _ARTICLES] or list(q.core)
    glued = "".join(core)
    out = []
    for nm in names:
        ct, te, _ = _analyze(nm)
        if not ct or not core:
            out.append(False)
            continue
        lead = _lead_skip(ct, _TAGS)
        words = ct[lead:te]
        ok = _is_exact_title(list(ct[:te]), core, glued)         # the file starts with the typed title itself
        if not ok:
            ok = _is_exact_title(list(words), core, glued)       # ... or after a channel / site name
        if not ok:
            for k in (1, 2):                  # unknown channel name in front?
                if k < len(words) and words[k - 1] not in _ARTICLES and not words[k - 1].isdigit():
                    rest = list(words[k:])
                    if _is_exact_title(rest, core, glued) and tuple(rest[:_TITLE_KEY_WORDS]) in _BARE:
                        ok = True
                        break
        out.append(ok)
    return out


# What may stand in front of a title: [group tags], www.site.xyz, @channel, "The / A / An".
_PFX_LEAD = (r"^(?:[\[\(\{][^\]\)\}]*[\]\)\}][\W_]*"
             r"|www[\W_]+[a-z0-9]+(?:[\W_]+[a-z]{2,4}){1,2}[\W_]+"
             r"|@[a-z0-9_]+[\W_]+)*[\W_]*(?:(?:the|a|an)[\W_]+)?")


def prefix_regex(search):
    """Regex (case-insensitive) for file names whose TITLE STARTS with the search, or None when the
    search is too loose to be worth a direct lookup. Used when the normal quick list holds only junk
    (\"o m\": two one-letter words, MongoDB cannot use its text index for them)."""
    core = make_query(search).core
    if not core or (len(core) == 1 and len(core[0]) < 3):
        return None
    if not all(re.fullmatch(r"[a-z0-9]+", t) for t in core):
        return None
    words = [r"['\u2019]?".join(re.escape(c) for c in t) for t in core]
    return _PFX_LEAD + r"[\W_]+".join(words)


def classify(name, q, tags=None):
    """Tier of ONE file name (no result list to compare with - see rank_tiers)."""
    return rank_tiers([name], q)[0]


# ======================================================================
#  TYPO RESOLVER
# ======================================================================
def phon(w):
    """Sound-alike key for Indian + English spellings:
    kanthara / kantara / kantaara -> kantara,  dhurandhar / durandar -> durandar,
    bhool / bul -> bul,  baahubali / bahubali -> bahubali,  dunky / dunki -> dunki"""
    if not w or w.isdigit():
        return w
    s = w.replace("ph", "f").replace("ch", "\x01")
    s = re.sub(r"c(?=[eiy])", "s", s).replace("c", "k")
    s = s.replace("\x01", "c")
    for a, b in (("kh", "k"), ("gh", "g"), ("th", "t"), ("dh", "d"), ("bh", "b"), ("jh", "j"), ("sh", "s")):
        s = s.replace(a, b)
    s = s.replace("w", "v").replace("z", "j").replace("q", "k")
    s = s.replace("ee", "i").replace("oo", "u")
    if len(s) > 2 and s.endswith("y"):
        s = s[:-1] + "i"
    return re.sub(r"(.)\1+", r"\1", s)


def osa(a, b, maxd):
    """Edit distance where one swap of two neighbouring letters costs 1 (kanatra -> kantara).
    Returns maxd + 1 as soon as it is clear the distance is larger than maxd."""
    if a == b:
        return 0
    la, lb = len(a), len(b)
    if abs(la - lb) > maxd:
        return maxd + 1
    if not la or not lb:
        return max(la, lb)
    prev2 = None
    prev = list(range(lb + 1))
    for i in range(1, la + 1):
        ca = a[i - 1]
        cur = [i] + [0] * lb
        rmin = i
        for j in range(1, lb + 1):
            cb = b[j - 1]
            v = prev[j - 1] + (0 if ca == cb else 1)
            x = prev[j] + 1
            if x < v:
                v = x
            x = cur[j - 1] + 1
            if x < v:
                v = x
            if i > 1 and j > 1 and ca == b[j - 2] and a[i - 2] == cb:
                x = prev2[j - 2] + 1
                if x < v:
                    v = x
            cur[j] = v
            if v < rmin:
                rmin = v
        if rmin > maxd:
            return maxd + 1
        prev2, prev = prev, cur
    return prev[lb]


def _allowed(m):
    return 1 if m <= 5 else 2 if m <= 10 else 3 if m <= 16 else 4


def sim(a, b):
    """0..1 similarity (1 = identical); 0 when more edits are needed than a human typo allows."""
    m = max(len(a), len(b))
    if not m:
        return 0.0
    lim = _allowed(m)
    d = osa(a, b, lim)
    return 0.0 if d > lim else 1.0 - d / m


SUGGEST_MIN = 0.66      # weakest score that may be offered as "did you mean"
AUTO_MIN = 0.90         # score needed to search the corrected name automatically (names up to 6 letters)
AUTO_MIN_LONG = 0.85    # ... for longer names (one typo in a long name is unmistakable)
AUTO_LONG_LEN = 6       # "longer" = this many letters or more
AUTO_GAP = 0.06         # ... and no different title may be this close
AUTO_MIN_LEN = 5        # ... and the typed name needs at least this many letters

_ROMAN = frozenset(("ii", "iii", "iv", "vi", "vii", "viii", "ix", "xi", "xii"))


class _Stem:
    __slots__ = ("n", "raw", "pt", "count")

    def __init__(self, n, raw, count):
        self.n = n
        self.raw = raw
        self.pt = [phon(t) for t in n]
        self.count = count


class Resolution:
    __slots__ = ("autofix", "suffix", "suggestions", "typed")

    def __init__(self, typed=""):
        self.autofix = None        # corrected name to search right away (without the suffix)
        self.suffix = ""           # year / season / quality words the user typed after the name
        self.suggestions = []      # [(label, search_text, score)] best first
        self.typed = typed

    def __bool__(self):
        return bool(self.autofix or self.suggestions)


def pretty(raw_tokens):
    out = []
    for i, t in enumerate(raw_tokens):
        if _YEAR_RE.match(t) and i == len(raw_tokens) - 1 and i > 0:
            out.append("(" + t + ")")
        elif t in _ROMAN:
            out.append(t.upper())
        else:
            out.append(t.capitalize())
    return " ".join(out)


def _collapse_repeats(words):
    """'durandar durandhar' -> 'durandar': the same word typed twice with different spellings
    (they sound the same) is one word. A real repeat ("bang bang") is left alone."""
    out = []
    for w in words:
        if out and len(w) >= 4 and w != out[-1] and phon(w) == phon(out[-1]):
            continue
        out.append(w)
    return out


def split_query(query):
    """'kantra 2022 hindi' -> (['kantra'], ['2022', 'hindi'])  title words / trailing year-quality words."""
    toks = _tokens(query)
    for i, t in enumerate(toks):
        n = _norm(t)
        if i >= 1 and (_YEAR_RE.match(n) or _is_stop(n)):
            return toks[:i], toks[i:]
    return toks, []


class LibraryIndex:
    """Every title that exists in the library, ready for fuzzy matching."""

    def __init__(self, names, tags=None):
        self.tags = set(tags) if tags is not None else set(_TAGS)
        by_key = {}
        for name in names:
            ct, title_end, raw = _analyze(name)
            if not ct:
                continue
            lead = _lead_skip(ct, self.tags)
            end = title_end
            if end < len(ct) and _YEAR_RE.match(ct[end]):
                end += 1                       # a movie's year belongs to its title
            n = ct[lead:end][:7]
            r = raw[lead:end][:7]
            if not n or len("".join(n)) < 2:
                continue
            key = " ".join(n)
            hit = by_key.get(key)
            if hit is None:
                by_key[key] = [n, r, 1]
            else:
                hit[2] += 1
        self.stems = [_Stem(n, r, c) for n, r, c in by_key.values()]
        self.vocab = {t for st in self.stems for t in st.n}      # every word of every title
        self.bi = defaultdict(list)
        for idx, st in enumerate(self.stems):
            p = "".join(st.pt)
            for b in {p[i:i + 2] for i in range(len(p) - 1)}:
                self.bi[b].append(idx)

    def __len__(self):
        return len(self.stems)

    # ---- candidate search -------------------------------------------------
    def _candidates(self, qp, cap=400):
        bg = {qp[i:i + 2] for i in range(len(qp) - 1)}
        if not bg:
            return []
        hits = Counter()
        for b in bg:
            for idx in self.bi.get(b, ()):
                hits[idx] += 1
        need = max(2, int(len(bg) * 0.35))
        cands = [(c, i) for i, c in hits.items() if c >= need]
        cands.sort(reverse=True)
        return [i for _, i in cands[:cap]]

    # ---- score one stem ---------------------------------------------------
    @staticmethod
    def _windows(qn, qg, qp, T, P, kmax):
        """Best (score, k, j, 0) of the typed name against any window of the title words T / P
        (k = leading words skipped, j = end word of the window), or None."""
        nq, lq = len(qn), len(qg)
        short = lq <= 4
        best = None
        for k in range(0, min(kmax, len(T))):
            if k and T[k - 1].isdigit():          # a number is part of a title, never a channel tag
                break
            acc_g, acc_p = "", ""
            for j in range(k, min(len(T), k + nq + 2)):
                prev_len = len(acc_g)
                acc_g += T[j]
                acc_p += P[j]
                if short and acc_g[0] != qg[0] and acc_p[0] != qp[0]:
                    break
                s = sim(qg, acc_g)
                s2 = sim(qp, acc_p) - 0.03
                if s2 > s:
                    s = s2
                if prev_len < lq < len(acc_g) and lq >= 3:      # half-typed last word
                    seg = lq - prev_len                          # letters typed of that last word
                    # a very short ending ("war" vs "sar|kar") must be exactly the start of the word
                    if seg >= 5 or acc_g[prev_len:lq] == qg[prev_len:]:
                        ps = sim(qg, acc_g[:lq])
                        ps2 = (sim(qp, acc_p[:len(qp)]) - 0.03) * 0.95
                        ps = max(ps, ps2) * 0.93 * (0.80 + 0.20 * min(1.0, lq / len(acc_g)))
                        if ps > s:
                            s = ps
                if s > 0:
                    s += 0.03 if k == 0 else 0.0
                    if best is None or s > best[0]:
                        best = (min(s, 1.0), k, j + 1, 0)
        return best

    @staticmethod
    def _score(qn, qg, qp, st):
        """Best (score, k, j, reordered) for the typed name against this title.
        k = leading words skipped (an unknown channel tag), j = end word of the matched window.
        reordered: 0 normal, 1 words in another order, 2 little words (the / a / an) left out or
        added by the user - such a match is only ever SUGGESTED, never searched automatically."""
        T, P = st.n, st.pt
        nq = len(qn)
        best = LibraryIndex._windows(qn, qg, qp, T, P, 3)
        # "house of dragan" for "House of the Dragon": the little words do not count, so compare
        # both sides without them. (Without this the match only worked through a lucky phonetic
        # coincidence: 4 edits is more than a 16-letter name may have.)
        keep = [i for i, t in enumerate(T) if t not in _ARTICLES]
        qn2 = [w for w in qn if w not in _ARTICLES]
        if qn2 and len(qn2) >= 2 and (len(keep) < len(T) or len(qn2) < nq):
            T2 = [T[i] for i in keep]
            if T2:
                qg2 = "".join(qn2)
                qp2 = "".join(phon(t) for t in qn2)
                sb = LibraryIndex._windows(qn2, qg2, qp2, T2, [P[i] for i in keep], 1)
                if sb:
                    soft = sb[0] * 0.97
                    if best is None or soft > best[0] + 0.02:
                        best = (min(soft, 1.0), 0, len(T), 2)
        if nq >= 2 and len(T) >= nq:                             # words in another order
            ss = sim("".join(sorted(qn)), "".join(sorted(T[:nq]))) * 0.93
            if ss > 0 and (best is None or ss > best[0]):
                best = (ss, 0, nq, 1)
        return best

    # ---- public -----------------------------------------------------------
    def resolve(self, query, limit=5):
        res = Resolution(typed=query)
        title_raw, suffix_raw = split_query(query)
        qn = _collapse_repeats([_norm(t) for t in title_raw])
        qg = "".join(qn)
        if len(qg) < 3 or qg.isdigit():
            return res
        res.suffix = " ".join(suffix_raw)
        qp = "".join(phon(t) for t in qn)

        scored = []
        for idx in self._candidates(qp):
            st = self.stems[idx]
            sc = self._score(qn, qg, qp, st)
            if sc and sc[0] >= SUGGEST_MIN:
                scored.append((sc[0], st.count, idx, sc[1], sc[2], sc[3]))
        if not scored:
            return res
        scored.sort(key=lambda x: (-x[0], -x[1]))

        best_score = scored[0][0]
        sugg, seen = [], set()
        for s, cnt, idx, k, j, _ro in scored:
            if s < max(SUGGEST_MIN, best_score - 0.18):
                break
            st = self.stems[idx]
            kk = 0 if all(t in _ARTICLES for t in st.n[:k]) else k      # "The Dark Knight" keeps its "The"
            search = " ".join(st.raw[kk:])
            if search in seen:
                continue
            seen.add(search)
            sugg.append((pretty(st.raw[kk:]), search, round(s, 3)))
            if len(sugg) >= limit:
                break
        res.suggestions = sugg

        if AUTOFIX_ON and len(qg) >= AUTO_MIN_LEN and best_score >= (AUTO_MIN if len(qg) < AUTO_LONG_LEN else AUTO_MIN_LONG):
            s, cnt, idx, k, j, reordered = scored[0]
            if reordered == 2:                    # the user left out / added "the": ask, do not guess
                return res
            kk = 0 if all(t in _ARTICLES for t in self.stems[idx].n[:k]) else k
            corrected = " ".join(self.stems[idx].raw[kk:j])
            # Every typed word is a real library word, only that combination does not exist
            # ("sicario beast" vs "sicario heat"): probably not a typo -> suggest, never auto-search.
            if not reordered and all(t in self.vocab for t in qn):
                return res
            rival = False
            for s2, _, idx2, k2, j2, _ro2 in scored[1:]:
                if s2 < best_score - AUTO_GAP:
                    break
                kk2 = 0 if all(t in _ARTICLES for t in self.stems[idx2].n[:k2]) else k2
                if " ".join(self.stems[idx2].raw[kk2:j2]) != corrected:
                    rival = True
                    break
            if not rival and corrected:
                res.autofix = corrected
        return res
