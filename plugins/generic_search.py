# generic_search.py
# ---------------------------------------------------------------------
# Goflix: stop "mkv" (and similar) searches from overloading the bot.
#
# A query made ONLY of format / codec / quality / source words ("mkv", "720p",
# "x264 hevc", "hdrip" ...) matches an enormous part of the library. The normal
# search then pulled up to 50,000 files per database, ran a regex over every one
# of them and warmed a second 50,000-file pool in the background - that is what
# froze the bot. For these queries we instead take only the newest
# GENERIC_POOL_SIZE matches (default 240 = 30 pages), skip the 50k pool and the
# prefix filter, and still show HD files before HDTC / PreDVD.
#
# Koyeb env vars (all optional):
#   GENERIC_POOL_SIZE=240          how many files a generic search may list
#   GENERIC_QUERY_WORDS=foo,bar    extra words to treat as generic
#   GENERIC_QUERY_OFF=1            switch this protection off
# ---------------------------------------------------------------------
import os
import re

GENERIC_POOL_SIZE = max(16, int(os.environ.get("GENERIC_POOL_SIZE", 240)))
_OFF = os.environ.get("GENERIC_QUERY_OFF", "").strip().lower() in ("1", "true", "yes", "on")

GENERIC_WORDS = set("""
mkv mp4 avi webm mov m4v ts
480p 540p 576p 720p 1080p 1440p 2160p 4k 2k hd fhd uhd sd
x264 x265 h264 h265 hevc avc av1 10bit 8bit hdr hdr10 dolby aac ac3 dd5 ddp eac3 dts
web dl webdl webrip hdrip bluray blu ray bdrip brrip dvdrip dvdscr hdtc predvd hdcam camrip rip
esub esubs sub subs dual multi audio hq org orig original
hindi english tamil telugu malayalam kannada
""".split())

for _w in os.environ.get("GENERIC_QUERY_WORDS", "").split(","):
    _w = re.sub(r"[^a-z0-9]+", "", _w.strip().lower())
    if _w:
        GENERIC_WORDS.add(_w)

_WORD_RE = re.compile(r"[a-z0-9]+")


def is_generic_query(search):
    """True when EVERY word of the search is a generic format/quality/language word."""
    if _OFF or not search:
        return False
    words = _WORD_RE.findall(search.lower())
    return bool(words) and all(w in GENERIC_WORDS for w in words)
