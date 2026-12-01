# print_type.py
# ---------------------------------------------------------------------
# Goflix: HDTC / PreDVD ("low print") handling.
#   * order_hd_first(files)  -> normal/HD files first, HDTC + PreDVD files LAST
#                               (order inside each group is unchanged = newest first)
#   * print_label(name)      -> "HDTC" / "PreDVD" (or "" for a normal file)
#   * strip_print_tag(text)  -> removes the tag from a name so it is not shown twice
# If a search only has HDTC / PreDVD files, they are simply all that is shown.
#
# Want more tags treated the same way? Koyeb env var (comma separated):
#     LOW_PRINT_EXTRA=hdcam,camrip,hdts
# ---------------------------------------------------------------------
import os
import re

_SEP = r"[\s._\-]?"
_EDGE_L = r"(?<![A-Za-z0-9])"
_EDGE_R = r"(?![A-Za-z0-9])"

# (label shown to the user, compiled pattern)
_TAGS = [
    ("HDTC",   re.compile(_EDGE_L + r"hd" + _SEP + r"tc(?:" + _SEP + r"rip)?" + _EDGE_R, re.I)),
    ("PreDVD", re.compile(_EDGE_L + r"pre" + _SEP + r"dvd(?:" + _SEP + r"rip)?" + _EDGE_R, re.I)),
]

for _extra in os.environ.get("LOW_PRINT_EXTRA", "").split(","):
    _extra = re.sub(r"[^a-z0-9]+", "", _extra.strip().lower())
    if _extra:
        _TAGS.append((_extra.upper(), re.compile(_EDGE_L + _SEP.join(re.escape(c) for c in _extra) + _EDGE_R, re.I)))


def print_label(name):
    """'HDTC' / 'PreDVD' (or an extra tag) if the file name has one, else ''."""
    if not name:
        return ""
    for label, rx in _TAGS:
        if rx.search(name):
            return label
    return ""


def is_low_print(name):
    return bool(print_label(name))


def strip_print_tag(text):
    """Remove the tag (and an empty [] / () it leaves behind) from a display name."""
    if not text:
        return text
    for _, rx in _TAGS:
        text = rx.sub("\x00", text)
    # drop ONE separator together with the tag: "Leo.2023.HDTC.x264.mkv" -> "Leo.2023.x264.mkv"
    text = re.sub(r"[\s._\-]\x00", "", text)
    text = text.replace("\x00", "")
    text = re.sub(r"[\[\(]\s*[\]\)]", " ", text)
    return re.sub(r"\s{2,}", " ", text).strip().lstrip("._- ")


def order_hd_first(files):
    """Stable split: every normal file first, every HDTC/PreDVD file after them."""
    good, low = [], []
    for f in files:
        name = (f.get("file_name") if hasattr(f, "get") else None) or ""
        (low if print_label(name) else good).append(f)
    return good + low
