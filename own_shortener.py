"""Goflix OWN verification shortener (self-hosted, no ads of its own).

What it is
----------
A 3-page verification flow that lives on the same web server as the stream pages
(the Koyeb URL in info.URL). The bot gives the user  <URL>/go/<token>  instead of an
outside shortener link. The user then goes through:

    PAGE 1  captcha (built in, no outside service, no keys)
    PAGE 2  empty ad slots + "Contact Goflix Admin" + wait OWN_SHORT_WAIT_P2 seconds  -> Continue
            (when the timer ends an arrow tells the user to scroll down to the Continue button)
    PAGE 3  VIDEO (or photo) on top + small game + empty ad columns + wait OWN_SHORT_WAIT_P3 s -> Continue
    END     "Thank you for choosing Goflix ... verification completed successfully" -> redirect to
            the Goflix bot on Telegram (works in a Telegram Mini App, the Telegram in-app browser
            and Chrome / other browsers). The bot's own verify-<id>-<token> check then does the
            real verification.

The waits are checked on the SERVER (signed tickets), so editing the page or its timer
in the browser does not skip them.

How to switch it on / off (no redeploy needed)
----------------------------------------------
Send the bot (in private, as an admin):

    /own_shortener auto     DEFAULT. The outside shortener (linkskito / shortwala) is used.
                            When it is DOWN or SLOW, this one is used automatically, and the
                            bot goes back to the outside shortener when it is fast again.
    /own_shortener on       always use this one
    /own_shortener off      never use this one (old behaviour)
    /own_shortener status   show the current mode, the outside shortener's health, timers, ad slots
    /own_shortener check    test the outside shortener right now (shows how many ms it takes)
    /own_shortener test     send yourself a test link, to look at the pages

The choice is saved in MongoDB, so it survives restarts. The first-start default can be set
with the OWN_SHORTENER_MODE environment variable (auto / on / off).

How to add YOUR ads
-------------------
EASIEST - from the bot (admin, private chat), no redeploy:  /ads  shows every slot, and
    /ads_p21 /ads_p22 /ads_p31 /ads_p32 /ads_p33  fill one (send a photo + link, or image link + link,
    or raw ad code), /ads_clear p21 empties one.
    /ads_p30 is the PAGE 3 TOP slot: send a VIDEO with the caption /ads_p30 https://link (plays on the
    page) and/or a PHOTO the same way (shown when there is no video, or when the video cannot play). See plugins/own_ads_cmd.py. An ad saved this way wins
    over the env vars / ADS below.

Or paste your ad code (the <script> / <ins> / <iframe> / <a><img> code your ad network gives
you) between the triple quotes of a slot in ADS below, or set it as an environment
variable on Koyeb:  OWN_AD_P2_TOP, OWN_AD_P2_BOTTOM, OWN_AD_P3_LEFT, OWN_AD_P3_TOP, OWN_AD_P3_RIGHT,
OWN_AD_P3_BOTTOM, and OWN_AD_HEAD (a script that must be in the page <head>).
A slot that is left empty shows an "Advertise here - contact Goflix Admin" box that
tells advertisers how to get their ad on the page.

Other environment variables (all optional)
------------------------------------------
OWN_SHORT_WAIT_P2   seconds to wait on page 2          (default 15)
OWN_SHORT_WAIT_P3   seconds to wait on page 3          (default 30)
OWN_ADMIN_URL       where "Contact Goflix Admin" goes  (default https://t.me/Goflix_AdminBot)
OWN_SHORTENER_BASE  public base URL of this server     (default info.URL)
OWN_LINK_TTL_HOURS  how long a link works              (default 24)
OWN_SHORT_SLOW_SECONDS  the outside shortener is called SLOW when its page needs longer (default 5)
OWN_SHORT_PROBE_EVERY   while it is slow, test it again every N seconds (default 120)
OWN_SHORTENER_SECRET  signing secret                   (default: derived from BOT_TOKEN)

NOTE: the bot flags a verification as a "bypass" when it is finished faster than
MIN_VERIFY_SECONDS (utils.py, default 50). For links made by THIS shortener, utils.get_token
lowers that limit to verify_min_seconds() (the two waits minus 5 s), because the pages enforce
their waits on the server - a real user can never finish sooner than the two waits.
"""
import asyncio
import base64
import hashlib
import hmac
import html
import json
import logging
import os
import random
import re
import time
from datetime import datetime

import aiohttp
from aiohttp import web

from info import BOT_TOKEN, URL

logger = logging.getLogger(__name__)


# ============================================================================
# 1) YOUR ADS - paste ad code between the triple quotes (or use the OWN_AD_* env vars)
# ============================================================================
ADS = {
    # A script that has to sit in the page <head> (some ad networks ask for this):
    "head": """""",
    # PAGE 2 - one banner above the timer, one below it:
    "p2_top": """""",
    "p2_bottom": """""",
    # PAGE 3 - top of the page: a video you send with /ads_p30 (or a photo / banner code here):
    "p3_top": """""",
    # PAGE 3 - two columns left/right of the game (on a phone they stack above/below it):
    "p3_left": """""",
    "p3_right": """""",
    # PAGE 3 - banner under the game:
    "p3_bottom": """""",
}


AD_SLOTS = ("head", "p2_top", "p2_bottom", "p3_top", "p3_left", "p3_right", "p3_bottom")
VIDEO_SLOTS = ("p3_top",)   # slots that can also play a video sent with the bot (see section 8)
_DB_ADS = {}  # slot -> HTML saved by the /ads_p21 ... /ads_p33 bot commands (filled by refresh_ads)


def _ad(slot):
    """Your ad code for this slot ('' = empty -> the 'advertise here' box is shown).
    Order: saved with a bot command  >  OWN_AD_* env var  >  the ADS dict above."""
    return (_DB_ADS.get(slot, "") or os.environ.get("OWN_AD_" + slot.upper(), "") or ADS.get(slot, "") or "").strip()


# ============================================================================
# 2) SETTINGS
# ============================================================================
def _env_int(name, default):
    try:
        return max(0, int(str(os.environ.get(name, default)).strip()))
    except (TypeError, ValueError):
        return default


WAIT_P2 = _env_int("OWN_SHORT_WAIT_P2", 15)            # seconds on page 2
WAIT_P3 = _env_int("OWN_SHORT_WAIT_P3", 30)            # seconds on page 3
LINK_TTL = _env_int("OWN_LINK_TTL_HOURS", 24) * 3600
TICKET_MAX_AGE = WAIT_P3 + WAIT_P2 + 3 * 3600          # a ticket stays valid this long
CAPTCHA_MAX_AGE = 15 * 60
ADMIN_URL = (os.environ.get("OWN_ADMIN_URL") or "https://t.me/Goflix_AdminBot").strip()
BRAND = "Goflix"
DEFAULT_MODE = (os.environ.get("OWN_SHORTENER_MODE") or "auto").strip().lower()
if DEFAULT_MODE not in ("auto", "on", "off"):
    DEFAULT_MODE = "auto"

BASE = (os.environ.get("OWN_SHORTENER_BASE") or URL or "").strip().rstrip("/")
if BASE and not BASE.startswith("http"):
    BASE = "https://" + BASE

def verify_min_seconds():
    """Fastest time (seconds after the link was made) a real user can finish these pages."""
    return max(5, WAIT_P2 + WAIT_P3 - 5)


SLOW_SECONDS = max(1, _env_int("OWN_SHORT_SLOW_SECONDS", 5))   # outside shortener slower than this = "slow"
PROBE_EVERY = max(20, _env_int("OWN_SHORT_PROBE_EVERY", 120))

_ALLOWED_DEST = (("a", "https://telegram.me/"), ("b", "https://t.me/"))


def _admin_handle():
    tail = ADMIN_URL.rstrip("/").rsplit("/", 1)[-1].split("?")[0]
    return "@" + tail if tail and not tail.startswith("+") else "Goflix Admin"


# ============================================================================
# 3) SIGNING (no database - everything is checked with a secret key, so it also
#    survives a restart / redeploy of the bot)
# ============================================================================
def _secret():
    key = os.environ.get("OWN_SHORTENER_SECRET") or BOT_TOKEN or "goflix-change-me"
    return hashlib.sha256(("goflix-own-shortener:" + key).encode()).digest()


def _sig(msg, n=20):
    return hmac.new(_secret(), msg.encode(), hashlib.sha256).hexdigest()[:n]


def _b64e(raw):
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _b64d(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _to36(n):
    digits, out = "0123456789abcdefghijklmnopqrstuvwxyz", ""
    while n:
        n, r = divmod(n, 36)
        out = digits[r] + out
    return out or "0"


def make_own_link(dest):
    """dest = the Telegram link the user must end up on (the bot's verify-<id>-<token> link).
    Returns the link to put on the Verify button."""
    for code, prefix in _ALLOWED_DEST:
        if dest.startswith(prefix):
            body = f"{code}{_to36(int(time.time()))}|{dest[len(prefix):]}"
            break
    else:
        raise ValueError("own shortener only links to Telegram (t.me) addresses")
    payload = _b64e(body.encode())
    return f"{BASE}/go/{payload}.{_sig('link|' + payload, 16)}"


def _parse_link(token):
    """-> the Telegram link inside a link token, or None if the token is forged/expired."""
    try:
        payload, _, sig = token.rpartition(".")
        if not payload or not hmac.compare_digest(_sig("link|" + payload, 16), sig):
            return None
        body = _b64d(payload).decode()
        head, rest = body.split("|", 1)
        prefix = dict(_ALLOWED_DEST).get(head[0])
        if not prefix or time.time() - int(head[1:], 36) > LINK_TTL:
            return None
        return prefix + rest
    except Exception:
        return None


def _thash(token):
    return hashlib.sha256(token.encode()).hexdigest()[:12]


def _ticket(stage, thash):
    body = f"{stage}.{int(time.time())}.{thash}"
    return f"{body}.{_sig('tk|' + body)}"


def _read_ticket(ticket, thash):
    """-> (stage, issued_at) for a genuine ticket of THIS link, else None."""
    try:
        stage, issued, th, sig = ticket.split(".")
        if th != thash or not hmac.compare_digest(_sig(f"tk|{stage}.{issued}.{th}"), sig):
            return None
        stage, issued = int(stage), int(issued)
        if time.time() - issued > TICKET_MAX_AGE or stage not in (2, 3):
            return None
        return stage, issued
    except Exception:
        return None


# ============================================================================
# 4) CAPTCHA (drawn as an SVG, so no image library is needed)
# ============================================================================
_CAP_CHARS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"        # no 0/O, 1/I/L
_USED_CAPTCHAS = {}                                    # nonce -> time; each captcha is ONE attempt


def _cap_code(thash, n, t):
    digest = hmac.new(_secret(), f"cap|{thash}|{n}|{t}".encode(), hashlib.sha256).digest()
    return "".join(_CAP_CHARS[b % len(_CAP_CHARS)] for b in digest[:5])


def _new_captcha(thash):
    return os.urandom(6).hex(), int(time.time())


def _cap_svg(code, seed):
    rnd = random.Random(seed)
    w, h = 230, 80
    colors = ["#7c5cff", "#12d6ff", "#ff6bd6", "#ffb340", "#2be08a", "#ffffff"]
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}">',
        '<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">'
        '<stop offset="0" stop-color="#121a3d"/><stop offset="1" stop-color="#1d2655"/></linearGradient></defs>',
        f'<rect width="{w}" height="{h}" rx="14" fill="url(#g)"/>',
    ]
    for _ in range(5):
        out.append(
            f'<path d="M{rnd.randint(0, w)} {rnd.randint(0, h)} Q{rnd.randint(0, w)} {rnd.randint(0, h)} '
            f'{rnd.randint(0, w)} {rnd.randint(0, h)}" stroke="{rnd.choice(colors[:5])}" stroke-opacity=".38" '
            f'stroke-width="{rnd.choice((1.2, 1.6, 2))}" fill="none"/>'
        )
    for i, ch in enumerate(code):
        x, y = 22 + i * 38 + rnd.randint(-3, 3), 55 + rnd.randint(-7, 7)
        out.append(
            f'<text x="{x}" y="{y}" font-size="{rnd.randint(34, 44)}" font-weight="800" '
            f'font-family="Verdana,Arial,sans-serif" fill="{rnd.choice(colors)}" '
            f'transform="rotate({rnd.randint(-26, 26)} {x} {y})">{ch}</text>'
        )
    for _ in range(18):
        out.append(f'<circle cx="{rnd.randint(0, w)}" cy="{rnd.randint(0, h)}" r="{rnd.choice((1, 1.5, 2))}" '
                   f'fill="{rnd.choice(colors)}" fill-opacity=".6"/>')
    out.append("</svg>")
    return "".join(out)


def _prune_used():
    if len(_USED_CAPTCHAS) > 4000:
        cutoff = time.time() - CAPTCHA_MAX_AGE
        for k in [k for k, v in _USED_CAPTCHAS.items() if v < cutoff]:
            _USED_CAPTCHAS.pop(k, None)


# ============================================================================
# 5) PAGE DESIGN
# ============================================================================
_CSS = r"""
:root{--bg1:#080c1c;--bg2:#141a3b;--glass:rgba(255,255,255,.058);--line:rgba(255,255,255,.12);--txt:#eef1ff;--mut:#9ba7d9;--a:#7c5cff;--b:#12d6ff;--ok:#2be08a;--warn:#ffb340}
*{box-sizing:border-box;margin:0;padding:0;-webkit-tap-highlight-color:transparent}
body{min-height:100vh;min-height:100dvh;font-family:system-ui,-apple-system,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;color:var(--txt);
background:radial-gradient(900px 520px at 12% -8%,rgba(124,92,255,.32),transparent 60%),radial-gradient(800px 480px at 100% 0,rgba(18,214,255,.17),transparent 55%),linear-gradient(165deg,var(--bg1),var(--bg2));
display:flex;flex-direction:column;align-items:center;padding:max(18px,env(safe-area-inset-top)) 14px max(26px,env(safe-area-inset-bottom));position:relative;overflow-x:hidden}
.orb{position:fixed;z-index:0;border-radius:50%;filter:blur(80px);opacity:.28;pointer-events:none;animation:drift 16s ease-in-out infinite alternate}
.o1{width:320px;height:320px;background:#7c5cff;left:-90px;top:30%}
.o2{width:280px;height:280px;background:#12d6ff;right:-80px;bottom:6%;animation-delay:-6s}
@keyframes drift{to{transform:translate(40px,-50px) scale(1.12)}}
.wrap{position:relative;z-index:1;width:100%;max-width:560px;display:flex;flex-direction:column;align-items:center;gap:16px}
.wrap.wide{max-width:1060px}
.brand{display:flex;align-items:center;gap:11px;margin-top:2px}
.logo{width:44px;height:44px;border-radius:14px;background:linear-gradient(135deg,#e50914,#ff4d4d);display:grid;place-items:center;box-shadow:0 10px 30px rgba(229,9,20,.5)}
.brand b{font-size:27px;letter-spacing:.16em;font-weight:900;background:linear-gradient(90deg,#ff6b6b,#e50914);-webkit-background-clip:text;background-clip:text;color:transparent}
.steps{display:flex;list-style:none;width:100%;max-width:440px}
.steps li{flex:1;text-align:center;position:relative;font-size:12px;color:var(--mut);font-weight:600}
.steps li i{display:grid;place-items:center;width:30px;height:30px;margin:0 auto 6px;border-radius:50%;font-style:normal;font-size:13px;font-weight:800;background:rgba(255,255,255,.07);border:1px solid var(--line);position:relative;z-index:1}
.steps li::before{content:"";position:absolute;top:14px;left:-50%;width:100%;height:2px;background:var(--line)}
.steps li:first-child::before{display:none}
.steps li.done i{background:var(--ok);border-color:var(--ok);color:#06231a}
.steps li.done::before,.steps li.on::before{background:linear-gradient(90deg,var(--ok),var(--a))}
.steps li.on i{background:linear-gradient(135deg,var(--a),var(--b));border-color:transparent;color:#fff;box-shadow:0 0 0 5px rgba(124,92,255,.22)}
.steps li.on{color:var(--txt)}
.card{width:100%;background:var(--glass);border:1px solid var(--line);border-radius:24px;padding:24px 20px;backdrop-filter:blur(14px);-webkit-backdrop-filter:blur(14px);box-shadow:0 24px 70px rgba(0,0,0,.45);text-align:center;display:flex;flex-direction:column;align-items:center;gap:15px}
h1{font-size:clamp(21px,5vw,28px);font-weight:850;line-height:1.2}
.sub{color:var(--mut);font-size:14.5px;line-height:1.5;max-width:460px}
.sub b{color:#fff}
.tag{display:inline-block;font-size:11px;font-weight:800;letter-spacing:.14em;color:var(--b);background:rgba(18,214,255,.1);border:1px solid rgba(18,214,255,.3);padding:5px 12px;border-radius:99px}
.btn{width:100%;max-width:360px;border:0;border-radius:15px;padding:15px 18px;font-size:16px;font-weight:800;color:#fff;cursor:pointer;background:linear-gradient(120deg,var(--a),#5a7bff 55%,var(--b));box-shadow:0 12px 32px rgba(92,110,255,.45);transition:transform .15s,filter .15s,opacity .15s}
.btn:hover:not(:disabled){transform:translateY(-1px);filter:brightness(1.08)}
.btn:active:not(:disabled){transform:scale(.98)}
.btn:disabled{opacity:.5;cursor:not-allowed;box-shadow:none;filter:grayscale(.35)}
.btn.ghost{background:rgba(255,255,255,.08);border:1px solid var(--line);box-shadow:none}
.mini{display:inline-block;text-decoration:none;font-size:13px;font-weight:700;color:#fff;background:linear-gradient(120deg,var(--a),var(--b));padding:9px 16px;border-radius:11px;margin-top:4px}
.msg{min-height:20px;font-size:13.5px;font-weight:600;color:var(--warn)}
.msg.ok{color:var(--ok)}
.cap{display:flex;align-items:center;gap:10px}
.cap img{border-radius:14px;border:1px solid var(--line);max-width:100%;height:auto;background:#101733}
.icon{width:46px;height:46px;border-radius:13px;border:1px solid var(--line);background:rgba(255,255,255,.07);color:#fff;font-size:21px;cursor:pointer}
.icon:active{transform:rotate(180deg)}
input.code{width:100%;max-width:360px;text-align:center;font-size:24px;letter-spacing:.42em;text-transform:uppercase;font-weight:800;padding:13px 10px 13px 18px;border-radius:15px;border:1px solid var(--line);background:rgba(0,0,0,.28);color:#fff;outline:none}
input.code:focus{border-color:var(--a);box-shadow:0 0 0 4px rgba(124,92,255,.25)}
input.code::placeholder{letter-spacing:.05em;font-size:15px;font-weight:600;color:#6f7bb0}
.ring{position:relative;width:132px;height:132px}
.ring svg{transform:rotate(-90deg);width:132px;height:132px}
.ring .bg{stroke:rgba(255,255,255,.1)}
.ring .fg{stroke:url(#rg);transition:stroke-dashoffset .3s linear}
.ring span{position:absolute;inset:0;display:grid;place-items:center;font-size:38px;font-weight:900}
.contact{width:100%;border:1px solid rgba(124,92,255,.4);background:linear-gradient(135deg,rgba(124,92,255,.16),rgba(18,214,255,.08));border-radius:18px;padding:15px 14px;font-size:14px;color:#dbe1ff;line-height:1.5}
.contact b{color:#fff}
.ad{width:100%;display:flex;justify-content:center;align-items:center;overflow:hidden;border-radius:16px}
.ad.banner{min-height:100px}.ad.rect{min-height:250px}.ad.tall{min-height:360px}
.ad-empty{width:100%;height:100%;min-height:inherit;border:2px dashed rgba(255,255,255,.2);border-radius:16px;padding:14px 12px;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:6px;background:rgba(255,255,255,.035);font-size:13px;color:var(--mut);line-height:1.45}
.ad-empty b{color:#fff;font-size:15px}
.ad-empty small{font-size:11.5px;opacity:.85}
.ad-tag{font-size:10px;font-weight:800;letter-spacing:.16em;color:var(--warn);border:1px solid rgba(255,179,64,.45);padding:3px 9px;border-radius:99px}
.ad.tall{min-height:250px}
.p3{width:100%;display:grid;grid-template-columns:1fr;gap:14px}
@media(min-width:900px){.p3{grid-template-columns:230px minmax(0,1fr) 230px;align-items:start}.ad.tall{min-height:360px}}
.game{background:rgba(0,0,0,.22);border:1px solid var(--line);border-radius:20px;padding:14px;display:flex;flex-direction:column;align-items:center;gap:12px}
.g-top{display:flex;justify-content:space-between;width:100%;max-width:340px;font-size:13px;color:var(--mut)}
.g-top b{color:#fff;font-size:16px}
.grid{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;width:100%;max-width:340px;touch-action:manipulation}
.hole{aspect-ratio:1;border:1px solid var(--line);border-radius:20px;cursor:pointer;position:relative;display:grid;place-items:center;background:linear-gradient(145deg,#1b2455,#0e1432);box-shadow:inset 0 -8px 14px rgba(0,0,0,.35),0 4px 14px rgba(0,0,0,.35);transition:background .12s}
.pop{font-size:clamp(30px,9vw,46px);line-height:1;opacity:0;transform:scale(.3) translateY(14px);transition:opacity .08s,transform .12s;pointer-events:none}
.hole.up .pop{opacity:1;transform:scale(1) translateY(0)}
.hole.hit{background:linear-gradient(145deg,#0b4a2e,#1f9d63)}
.bar{width:100%;height:10px;border-radius:99px;background:rgba(255,255,255,.09);overflow:hidden}
.bar i{display:block;height:100%;width:0;background:linear-gradient(90deg,var(--a),var(--b));border-radius:99px;transition:width 1s linear}
.clock{font-variant-numeric:tabular-nums;font-size:clamp(30px,8vw,44px);font-weight:900;letter-spacing:.04em}
.fin{display:flex;flex-direction:column;align-items:center;gap:12px;padding:10px 0}
.fin .tick{width:84px;height:84px;border-radius:50%;display:grid;place-items:center;font-size:44px;background:linear-gradient(135deg,var(--ok),#12d6ff);color:#04241a;animation:pulse 1.4s ease-out infinite}
@keyframes pulse{0%{box-shadow:0 0 0 0 rgba(43,224,138,.55)}100%{box-shadow:0 0 0 26px rgba(43,224,138,0)}}
.hidden{display:none!important}
.foot{position:relative;z-index:1;margin-top:20px;font-size:12px;color:#7d89bd;text-align:center;line-height:1.7}
.foot b{color:#aab5e8}
.hint{display:none;flex-direction:column;align-items:center;gap:1px;width:100%;max-width:380px;padding:10px 16px;border-radius:16px;border:1px solid rgba(124,92,255,.6);background:rgba(124,92,255,.16);color:#fff;font-size:14.5px;font-weight:800;cursor:pointer;animation:glow 1.6s ease-in-out infinite}
.hint.show{display:flex}
.hint .arr{font-size:26px;line-height:1;animation:bob .9s ease-in-out infinite}
@keyframes bob{0%,100%{transform:translateY(-4px)}50%{transform:translateY(7px)}}
@keyframes glow{0%,100%{box-shadow:0 0 0 0 rgba(124,92,255,.5)}50%{box-shadow:0 0 0 10px rgba(124,92,255,0)}}
.btn.ready{animation:readyp 1.4s ease-out infinite}
@keyframes readyp{0%{box-shadow:0 0 0 0 rgba(124,92,255,.65)}100%{box-shadow:0 0 0 18px rgba(124,92,255,0)}}
.vbox{width:100%;max-width:640px;margin:0 auto}
.vwrap{display:flex;flex-direction:column;align-items:center;gap:10px}
.vwrap video{width:100%;max-height:62vh;border-radius:16px;background:#000;display:block;border:1px solid var(--line)}
"""

_LOGO = ('<svg width="24" height="24" viewBox="0 0 24 24" fill="#fff"><path d="M8 5.2v13.6a1 1 0 0 0 1.5.86l11-6.8a1 1 0 0 0 0-1.72l-11-6.8A1 1 0 0 0 8 5.2z"/></svg>')


_JS_COMMON = r"""
window.gfTg=function(){try{var t=window.Telegram&&window.Telegram.WebApp;if(t&&(t.initData||(t.platform&&t.platform!=='unknown')))return t}catch(e){}return null};
window.gfOpenBot=function(dest){
 dest=String(dest).replace(/^https?:\/\/telegram\.me\//i,'https://t.me/');
 var t=window.gfTg();
 if(t&&t.openTelegramLink){try{t.openTelegramLink(dest);setTimeout(function(){try{t.close()}catch(e){}},700);return}catch(e){}}
 location.href=dest;
};
window.addEventListener('load',function(){var t=window.gfTg();if(t){try{t.ready();t.expand();if(t.setHeaderColor)t.setHeaderColor('#080c1c');if(t.setBackgroundColor)t.setBackgroundColor('#080c1c')}catch(e){}}});
"""

_HINT = ('<div class="hint" id="hint" role="button" tabindex="0"><span class="arr">&#11015;</span>'
         '<span>Time is up! Scroll down &amp; tap <b>Continue</b></span><span class="arr">&#11015;</span></div>')


def _steps(active):
    labels = ("Captcha", "Wait", "Finish")
    items = []
    for i, label in enumerate(labels, 1):
        cls = "done" if i < active else ("on" if i == active else "")
        mark = "&#10003;" if i < active else str(i)
        items.append(f'<li class="{cls}"><i>{mark}</i>{label}</li>')
    return '<ol class="steps">' + "".join(items) + "</ol>"


def _slot(name, kind):
    """One ad slot: YOUR ad code if you filled it in, otherwise the 'advertise here' box."""
    code = _ad(name)
    if code:
        return f'<div class="ad {kind}">{code}</div>'
    return (
        f'<div class="ad {kind}"><div class="ad-empty">'
        '<span class="ad-tag">AD SPACE</span>'
        '<b>Your ad can be here</b>'
        f'<span>Want to reach thousands of Goflix users? Message the Goflix Admin on Telegram '
        f'({html.escape(_admin_handle())}) with your banner and link.</span>'
        '<small>1. Tap the button &nbsp;2. Send banner + link &nbsp;3. Go live</small>'
        f'<a class="mini" href="{html.escape(ADMIN_URL, quote=True)}" target="_blank" rel="noopener">Contact Goflix Admin</a>'
        '</div></div>'
    )


def _js(value):
    """A Python value as a safe JavaScript literal."""
    return json.dumps(value).replace("</", "<\\/")


def _page(title, stage, inner, script="", wide=False):
    head_ad = _ad("head")
    return (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">'
        '<meta name="robots" content="noindex,nofollow"><meta name="theme-color" content="#080c1c">'
        '<script async src="https://telegram.org/js/telegram-web-app.js"></script>'
        f'<title>{html.escape(title)} - {BRAND}</title><style>{_CSS}</style>{head_ad}</head><body>'
        '<div class="orb o1"></div><div class="orb o2"></div>'
        f'<div class="wrap{" wide" if wide else ""}">'
        f'<div class="brand"><div class="logo">{_LOGO}</div><b>GOFLIX</b></div>'
        f'{_steps(stage) if stage else ""}'
        f'<div class="card">{inner}</div></div>'
        f'<div class="foot">&copy; {datetime.now().year} <b>{BRAND}</b>. All rights reserved.<br>'
        'Free movies &amp; series on Telegram</div>'
        f'<script>{_JS_COMMON}{script}</script></body></html>'
    )


def _html(text, status=200):
    return web.Response(
        text=text, status=status, content_type="text/html", charset="utf-8",
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
    )


def _error_page(title, text):
    inner = (f'<h1>{html.escape(title)}</h1><p class="sub">{html.escape(text)}</p>'
             '<p class="sub">Go back to Telegram and tap <b>Verify</b> again to get a fresh link.</p>')
    return _html(_page(title, 0, inner), status=410)


# ---------------------------------------------------------------- page 1: captcha
_JS_P1 = r"""
(function(){
var K=%%K%%,N=%%N%%,T=%%T%%;
var img=document.getElementById('img'),inp=document.getElementById('inp'),go=document.getElementById('go'),msg=document.getElementById('msg'),nw=document.getElementById('nw');
function show(n,t){N=n;T=t;img.src='/go-cap?k='+encodeURIComponent(K)+'&n='+n+'&t='+t;inp.value='';}
function fresh(){fetch('/go-api/newcap?k='+encodeURIComponent(K)).then(function(r){return r.json()}).then(function(d){if(d.ok)show(d.n,d.t)}).catch(function(){});}
nw.onclick=fresh;
function submit(){
 var a=inp.value.trim();if(a.length<5){msg.className='msg';msg.textContent='Enter the 5 characters shown above.';return;}
 go.disabled=true;msg.className='msg';msg.textContent='Checking...';
 fetch('/go-api/captcha',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({k:K,n:N,t:T,a:a})})
 .then(function(r){return r.json()}).then(function(d){
  if(d.ok){msg.className='msg ok';msg.textContent='Verified! Loading next step...';location.href='/go/'+K+'?k='+encodeURIComponent(d.ticket);return;}
  msg.className='msg';msg.textContent=d.err||'Wrong code, try again.';if(d.n)show(d.n,d.t);go.disabled=false;
 }).catch(function(){msg.className='msg';msg.textContent='Network problem. Please try again.';go.disabled=false;});
}
go.onclick=submit;inp.addEventListener('keydown',function(e){if(e.key==='Enter')submit();});
})();
"""


def _render_p1(token):
    thash = _thash(token)
    n, t = _new_captcha(thash)
    inner = (
        '<span class="tag">STEP 1 OF 3</span>'
        '<h1>Verify you are human</h1>'
        '<p class="sub">Type the 5 characters you see below to unlock your Goflix file.</p>'
        '<div class="cap">'
        f'<img id="img" width="230" height="80" alt="captcha" src="/go-cap?k={html.escape(token, quote=True)}&amp;n={n}&amp;t={t}">'
        '<button class="icon" id="nw" type="button" title="New code" aria-label="New code">&#8635;</button></div>'
        '<input class="code" id="inp" maxlength="5" placeholder="Enter code" autocomplete="off" '
        'autocapitalize="characters" autocorrect="off" spellcheck="false" inputmode="text">'
        '<button class="btn" id="go" type="button">Verify &amp; Continue &#10140;</button>'
        '<div class="msg" id="msg"></div>'
    )
    script = _JS_P1.replace("%%K%%", _js(token)).replace("%%N%%", _js(n)).replace("%%T%%", _js(t))
    return _html(_page("Verify you are human", 1, inner, script))


# ---------------------------------------------------------------- page 2: wait + contact
_JS_P2 = r"""
(function(){
var K=%%K%%,S=%%S%%,TOTAL=%%TOTAL%%,end=Date.now()+%%LEFT%%*1000;
var btn=document.getElementById('next'),secs=document.getElementById('secs'),secs2=document.getElementById('secs2'),ring=document.getElementById('fg'),msg=document.getElementById('msg'),hint=document.getElementById('hint'),iv=0;
var C=2*Math.PI*56;ring.style.strokeDasharray=C;
function tick(){
 var left=Math.max(0,Math.ceil((end-Date.now())/1000));
 secs.textContent=left;secs2.textContent=left;ring.style.strokeDashoffset=C*(TOTAL>0?Math.min(1,left/TOTAL):0);
 if(left<=0){clearInterval(iv);iv=0;btn.disabled=false;btn.innerHTML='Continue &#10140;';btn.classList.add('ready');hint.classList.add('show');}else{btn.disabled=true;btn.classList.remove('ready');hint.classList.remove('show');btn.textContent='Please wait '+left+'s';}
}
function run(){if(!iv)iv=setInterval(tick,250);tick();}
hint.onclick=function(){try{btn.scrollIntoView({behavior:'smooth',block:'center'})}catch(e){btn.scrollIntoView()}};
run();
btn.onclick=function(){
 btn.disabled=true;msg.className='msg';msg.textContent='';
 fetch('/go-api/next',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({k:K,s:S})})
 .then(function(r){return r.json()}).then(function(d){
  if(d.ok){location.href='/go/'+K+'?k='+encodeURIComponent(d.ticket);return;}
  if(d.wait){end=Date.now()+d.wait*1000;run();return;}
  msg.textContent=d.err||'Something went wrong. Please reload this page.';btn.disabled=false;
 }).catch(function(){msg.textContent='Network problem. Please try again.';btn.disabled=false;});
};
})();
"""


def _render_p2(token, ticket, elapsed):
    left = max(0, int(WAIT_P2 - elapsed + 0.999))
    inner = (
        '<span class="tag">STEP 2 OF 3</span>'
        '<h1>Almost there...</h1>'
        f'<p class="sub">Your link unlocks in <b id="secs">{left}</b> seconds. Please stay on this page.</p>'
        f'{_slot("p2_top", "banner")}'
        '<div class="ring"><svg viewBox="0 0 132 132"><defs><linearGradient id="rg" x1="0" y1="0" x2="1" y2="1">'
        '<stop offset="0" stop-color="#7c5cff"/><stop offset="1" stop-color="#12d6ff"/></linearGradient></defs>'
        '<circle class="bg" cx="66" cy="66" r="56" fill="none" stroke-width="10"/>'
        '<circle class="fg" id="fg" cx="66" cy="66" r="56" fill="none" stroke-width="10" stroke-linecap="round"/></svg>'
        f'<span id="secs2">{left}</span></div>'
        f'{_HINT}'
        '<div class="contact"><b>Need help, or want to advertise on Goflix?</b><br>'
        f'Contact the Goflix Admin on Telegram ({html.escape(_admin_handle())}).<br>'
        f'<a class="mini" href="{html.escape(ADMIN_URL, quote=True)}" target="_blank" rel="noopener">Contact Goflix Admin</a></div>'
        f'{_slot("p2_bottom", "banner")}'
        '<button class="btn" id="next" type="button" disabled>Please wait...</button>'
        '<div class="msg" id="msg"></div>'
    )
    script = (_JS_P2.replace("%%K%%", _js(token)).replace("%%S%%", _js(ticket))
              .replace("%%TOTAL%%", str(max(WAIT_P2, 1))).replace("%%LEFT%%", str(left)))
    return _html(_page("Please wait", 2, inner, script))


# ---------------------------------------------------------------- page 3: game + wait + finish
_JS_P3 = r"""
(function(){
var K=%%K%%,S=%%S%%,TOTAL=%%TOTAL%%,end=Date.now()+%%LEFT%%*1000;
var btn=document.getElementById('next'),clock=document.getElementById('clock'),bar=document.getElementById('bar'),msg=document.getElementById('msg'),hint=document.getElementById('hint'),iv=0;
/* ---- top video: autoplay (muted) and fall back to the photo / banner if it cannot play ---- */
var vid=document.getElementById('vid');
if(vid){var fb=document.getElementById('vfb');
 var bad=function(){var w=vid.parentNode;if(w)w.classList.add('hidden');if(fb)fb.classList.remove('hidden')};
 vid.addEventListener('error',bad);
 try{var pp=vid.play();if(pp&&pp.catch)pp.catch(function(){})}catch(e){}}
function two(n){return n<10?'0'+n:''+n}
function tick(){
 var left=Math.max(0,Math.ceil((end-Date.now())/1000));
 clock.textContent=two(Math.floor(left/60))+':'+two(left%60);
 bar.style.width=(TOTAL>0?Math.max(0,Math.min(100,100-left*100/TOTAL)):100)+'%';
 if(left<=0){clearInterval(iv);iv=0;btn.disabled=false;btn.innerHTML='Continue to Goflix Bot &#10140;';btn.classList.add('ready');hint.classList.add('show');}else{btn.disabled=true;btn.classList.remove('ready');hint.classList.remove('show');btn.textContent='Please wait '+two(Math.floor(left/60))+':'+two(left%60);}
}
function run(){if(!iv)iv=setInterval(tick,500);tick();}
hint.onclick=function(){try{btn.scrollIntoView({behavior:'smooth',block:'center'})}catch(e){btn.scrollIntoView()}};
run();
btn.onclick=function(){
 btn.disabled=true;msg.textContent='';
 fetch('/go-api/next',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({k:K,s:S})})
 .then(function(r){return r.json()}).then(function(d){
  if(d.ok&&d.dest){
   document.getElementById('main').classList.add('hidden');document.getElementById('done').classList.remove('hidden');
   if(vid){try{vid.pause()}catch(e){}}
   var o=document.getElementById('open');o.href=d.dest;o.onclick=function(e){e.preventDefault();gfOpenBot(d.dest)};
   var st=document.querySelectorAll('.steps li');for(var i=0;i<st.length;i++){st[i].className='done';st[i].firstChild.innerHTML='&#10003;';}
   try{window.scrollTo(0,0)}catch(e){}
   setTimeout(function(){gfOpenBot(d.dest)},2500);return;
  }
  if(d.wait){end=Date.now()+d.wait*1000;run();return;}
  msg.textContent=d.err||'Something went wrong. Please reload this page.';btn.disabled=false;
 }).catch(function(){msg.textContent='Network problem. Please try again.';btn.disabled=false;});
};
/* ---- small game: tap the popcorn ---- */
var grid=document.getElementById('grid'),sc=document.getElementById('sc'),bs=document.getElementById('bs'),tm=document.getElementById('tm'),play=document.getElementById('play');
var holes=[],score=0,best=0,running=false,left=20,act=-1,last=-1,popT=0,secT=0,hideT=0;
try{best=parseInt(localStorage.getItem('gfBest')||'0',10)||0}catch(e){}
bs.textContent=best;
function hide(){if(act>=0){holes[act].classList.remove('up');act=-1}}
function show(){hide();var n;do{n=Math.floor(Math.random()*9)}while(n===last);last=n;act=n;holes[n].classList.add('up');clearTimeout(hideT);hideT=setTimeout(hide,Math.max(420,880-score*12))}
function hit(i){if(!running||i!==act)return;score++;sc.textContent=score;var h=holes[i];h.classList.add('hit');setTimeout(function(){h.classList.remove('hit')},160);hide()}
function loop(){if(!running)return;show();popT=setTimeout(loop,Math.max(500,940-score*14))}
for(var i=0;i<9;i++){(function(i){var b=document.createElement('button');b.type='button';b.className='hole';b.setAttribute('aria-label','hole '+(i+1));b.innerHTML='<span class="pop">&#127871;</span>';b.addEventListener('pointerdown',function(e){e.preventDefault();hit(i)});grid.appendChild(b);holes.push(b)})(i)}
function end_(){running=false;clearTimeout(popT);clearInterval(secT);hide();if(score>best){best=score;bs.textContent=best;try{localStorage.setItem('gfBest',String(best))}catch(e){}}play.disabled=false;play.textContent='Time up! Score '+score+' - play again';}
play.onclick=function(){if(running)return;score=0;left=20;sc.textContent='0';tm.textContent='20';running=true;play.disabled=true;play.textContent='Tap the popcorn!';last=-1;loop();secT=setInterval(function(){left--;tm.textContent=left;if(left<=0)end_()},1000)};
})();
"""


def _p3_top():
    """The top of page 3: the video an admin sent with /ads_p30 (plays on its own, muted, with controls);
    a photo / banner / ad code in the same slot is the fallback when there is no video or it cannot play."""
    fallback = _slot("p3_top", "banner")
    meta = _VIDEO_META.get("p3_top")
    if not meta:
        return f'<div class="vbox">{fallback}</div>'
    src = f"/go-video/p3_top?v={int(meta.get('ts') or 0)}"
    link = (meta.get("link") or "").strip()
    more = (f'<a class="mini" href="{html.escape(link, quote=True)}" target="_blank" rel="noopener sponsored">Learn more</a>'
            if link else "")
    return (
        '<div class="vbox"><div class="vwrap">'
        f'<video id="vid" src="{html.escape(src, quote=True)}" muted loop autoplay playsinline webkit-playsinline '
        'preload="auto" controls controlslist="nodownload noremoteplayback" disablepictureinpicture></video>'
        f'{more}</div><div class="hidden" id="vfb">{fallback}</div></div>'
    )


def _render_p3(token, ticket, elapsed):
    left = max(0, int(WAIT_P3 - elapsed + 0.999))
    mm, ss = divmod(left, 60)
    main = (
        '<span class="tag">STEP 3 OF 3 &middot; FINAL</span>'
        '<h1>Play a quick game while you wait</h1>'
        f'{_p3_top()}'
        '<p class="sub">Your verification completes in <b>the countdown below</b>. Keep this page open.</p>'
        f'<div class="clock" id="clock">{mm:02d}:{ss:02d}</div>'
        '<div class="bar"><i id="bar"></i></div>'
        f'{_HINT}'
        '<div class="p3">'
        f'<div>{_slot("p3_left", "tall")}</div>'
        '<div class="game">'
        '<div class="g-top"><span>Score <b id="sc">0</b></span><span>Best <b id="bs">0</b></span><span>Time <b id="tm">20</b>s</span></div>'
        '<div class="grid" id="grid"></div>'
        '<button class="btn ghost" id="play" type="button">&#9654; Start game</button></div>'
        f'<div>{_slot("p3_right", "tall")}</div>'
        '</div>'
        f'{_slot("p3_bottom", "banner")}'
        '<button class="btn" id="next" type="button" disabled>Please wait...</button>'
        '<div class="msg" id="msg"></div>'
    )
    inner = (
        f'<div id="main" style="width:100%;display:flex;flex-direction:column;align-items:center;gap:15px">{main}</div>'
        '<div class="fin hidden" id="done"><div class="tick">&#10003;</div>'
        '<h1>Thank you for choosing Goflix!</h1>'
        '<p class="sub">Have a great day! &#127881;<br>Your verification was completed <b>successfully</b>.</p>'
        '<p class="sub">Redirecting you to the Goflix Bot...</p>'
        '<a class="btn" id="open" href="#" style="text-decoration:none;display:block;text-align:center">Open Goflix Bot &#10140;</a>'
        '<p class="sub" style="font-size:12.5px">Not redirected? Tap the button above.</p></div>'
    )
    script = (_JS_P3.replace("%%K%%", _js(token)).replace("%%S%%", _js(ticket))
              .replace("%%TOTAL%%", str(max(WAIT_P3, 1))).replace("%%LEFT%%", str(left)))
    return _html(_page("Final step", 3, inner, script, wide=True))


# ============================================================================
# 6) WEB HANDLERS
# ============================================================================
async def page_handler(request):
    token = request.match_info["token"]
    await refresh_ads()  # picks up ads saved with /ads_p21 ... (cached 20 s, never raises)
    if _parse_link(token) is None:
        return _error_page("This link has expired", "The verification link is not valid any more.")
    ticket = request.rel_url.query.get("k", "")
    info = _read_ticket(ticket, _thash(token)) if ticket else None
    if info is None:
        return _render_p1(token)
    stage, issued = info
    elapsed = time.time() - issued
    return _render_p2(token, ticket, elapsed) if stage == 2 else _render_p3(token, ticket, elapsed)


async def captcha_image(request):
    q = request.rel_url.query
    token, n, t = q.get("k", ""), q.get("n", ""), q.get("t", "")
    if _parse_link(token) is None or not n.isalnum() or not t.isdigit():
        raise web.HTTPNotFound()
    code = _cap_code(_thash(token), n, t)
    return web.Response(
        text=_cap_svg(code, f"{n}{t}"), content_type="image/svg+xml", charset="utf-8",
        headers={"Cache-Control": "no-store"},
    )


async def _json_body(request):
    try:
        data = await request.json()
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


async def new_captcha_api(request):
    token = request.rel_url.query.get("k", "")
    if _parse_link(token) is None:
        return web.json_response({"ok": False, "err": "Link expired."})
    n, t = _new_captcha(_thash(token))
    return web.json_response({"ok": True, "n": n, "t": t})


async def captcha_api(request):
    data = await _json_body(request)
    token, n, t, answer = str(data.get("k", "")), str(data.get("n", "")), str(data.get("t", "")), str(data.get("a", ""))
    if _parse_link(token) is None:
        return web.json_response({"ok": False, "err": "This link has expired. Go back to Telegram and tap Verify again."})
    thash = _thash(token)
    now = time.time()
    fresh = lambda: dict(zip(("n", "t"), _new_captcha(thash)))
    if not n.isalnum() or not t.isdigit() or now - int(t) > CAPTCHA_MAX_AGE or int(t) > now + 60:
        return web.json_response({"ok": False, "err": "Captcha expired. Try the new code.", **fresh()})
    if n in _USED_CAPTCHAS:
        return web.json_response({"ok": False, "err": "Please use the new code.", **fresh()})
    _USED_CAPTCHAS[n] = now                      # one attempt per captcha
    _prune_used()
    if not hmac.compare_digest(_cap_code(thash, n, t), answer.strip().upper()):
        return web.json_response({"ok": False, "err": "Wrong code. Try the new one.", **fresh()})
    return web.json_response({"ok": True, "ticket": _ticket(2, thash)})


async def next_api(request):
    data = await _json_body(request)
    token, ticket = str(data.get("k", "")), str(data.get("s", ""))
    dest = _parse_link(token)
    if dest is None:
        return web.json_response({"ok": False, "err": "This link has expired. Go back to Telegram and tap Verify again."})
    thash = _thash(token)
    info = _read_ticket(ticket, thash)
    if info is None:
        return web.json_response({"ok": False, "err": "Session expired. Please reload the page."})
    stage, issued = info
    need = WAIT_P2 if stage == 2 else WAIT_P3
    left = need - (time.time() - issued)
    if left > 0.5:
        return web.json_response({"ok": False, "wait": int(left + 0.999)})
    if stage == 2:
        return web.json_response({"ok": True, "ticket": _ticket(3, thash)})
    logger.info("[OWN-SHORT] verification pages completed")
    return web.json_response({"ok": True, "done": True, "dest": dest})


async def ad_image_handler(request):
    """Serves a banner that an admin sent to the bot with /ads_p21 ... (kept in MongoDB, so the
    bot token never appears in a page)."""
    slot = request.match_info["slot"]
    if slot not in AD_SLOTS:
        raise web.HTTPNotFound()
    img = await get_ad_image(slot)
    if not img:
        raise web.HTTPNotFound()
    try:
        body = base64.b64decode(img["b64"])
    except Exception:
        raise web.HTTPNotFound()
    ct = img.get("ct") if img.get("ct") in AD_IMAGE_TYPES else "image/jpeg"
    return web.Response(
        body=body, content_type=ct,
        headers={"Cache-Control": "public, max-age=300", "X-Content-Type-Options": "nosniff"},
    )


def _byte_range(header, size):
    """-> (start, end, is_partial) or None when the Range cannot be satisfied (browsers and the iPhone
    video player need real 206 answers, otherwise the video will not play / seek)."""
    if not header:
        return 0, size - 1, False
    m = re.fullmatch(r"\s*bytes\s*=\s*(\d*)\s*-\s*(\d*)\s*", header)
    if not m or not (m.group(1) or m.group(2)):
        return 0, size - 1, False
    first, last = m.groups()
    if first == "":
        n = int(last)
        if n == 0:
            return None
        start, end = max(0, size - n), size - 1
    else:
        start = int(first)
        end = min(int(last), size - 1) if last else size - 1
    if start >= size or start > end:
        return None
    return start, end, True


async def video_handler(request):
    """Plays the page-3 top video an admin sent to the bot with /ads_p30 (kept in MongoDB)."""
    slot = request.match_info["slot"]
    if slot not in VIDEO_SLOTS:
        raise web.HTTPNotFound()
    await refresh_ads()
    got = await get_video(slot)
    if not got:
        raise web.HTTPNotFound()
    ct, body = got
    size = len(body)
    parsed = _byte_range(request.headers.get("Range"), size)
    if parsed is None:
        return web.Response(status=416, headers={"Content-Range": f"bytes */{size}"})
    start, end, partial = parsed
    headers = {"Accept-Ranges": "bytes", "Cache-Control": "public, max-age=300", "X-Content-Type-Options": "nosniff"}
    if partial:
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    return web.Response(status=206 if partial else 200, body=body[start:end + 1], content_type=ct, headers=headers)


def add_routes(routes):
    """Call this ONCE on plugins/route.py's route table, above its catch-all "/{path}" route."""
    routes.get(r"/go/{token}", allow_head=True)(page_handler)
    routes.get("/go-cap")(captcha_image)
    routes.get("/go-api/newcap")(new_captcha_api)
    routes.post("/go-api/captcha")(captcha_api)
    routes.post("/go-api/next")(next_api)
    routes.get(r"/go-ad/{slot}", allow_head=True)(ad_image_handler)
    routes.get(r"/go-video/{slot}", allow_head=True)(video_handler)


# ============================================================================
# 7) THE SWITCH (used by utils.get_token and the /own_shortener command)
# ============================================================================
_MODE_KEY = "own_shortener_mode"
_mode_cache = {"v": None, "t": 0.0}


async def _read_mode():
    mode = DEFAULT_MODE
    try:
        from database.users_chats_db import db
        from utils import temp
        if temp.ME:
            mode = await asyncio.wait_for(db.get_bot_setting(temp.ME, _MODE_KEY, DEFAULT_MODE), timeout=2.5)
    except Exception as e:
        logger.warning(f"[OWN-SHORT] could not read the saved mode, using the last known one: {e}")
        mode = _mode_cache["v"] or DEFAULT_MODE
    if mode not in ("auto", "on", "off"):
        mode = DEFAULT_MODE
    _mode_cache.update(v=mode, t=time.time(), busy=False)
    return mode


async def get_mode():
    """'auto' | 'on' | 'off'  (saved in MongoDB by /own_shortener).
    SPEED FIX: this is asked for EVERY verification link. Every 20 s the saved value used to be read from
    MongoDB while the user waited (and a slow database made that wait long). Now the last known value is
    answered at once and refreshed in the background; only the very first call after a restart reads it
    (at most 2.5 s)."""
    if _mode_cache["v"]:
        if time.time() - _mode_cache["t"] >= 20 and not _mode_cache.get("busy"):
            _mode_cache["busy"] = True
            try:
                asyncio.get_running_loop().create_task(_read_mode())
            except RuntimeError:
                _mode_cache["busy"] = False
        return _mode_cache["v"]
    return await _read_mode()


async def set_mode(mode):
    mode = (mode or "").lower()
    if mode not in ("auto", "on", "off"):
        raise ValueError("mode must be auto, on or off")
    from database.users_chats_db import db
    from utils import temp
    await db.update_bot_setting(temp.ME, _MODE_KEY, mode)
    _mode_cache.update(v=mode, t=time.time())
    return mode


def ad_slots_status():
    """{'p2_top': True/False, ...}  True = YOUR ad code is in that slot."""
    return {k: bool(_ad(k)) for k in AD_SLOTS}


# ============================================================================
# 8) ADS SAVED WITH BOT COMMANDS (/ads_p21 ... /ads_p33, see plugins/own_ads_cmd.py)
# ============================================================================
AD_IMAGE_TYPES = ("image/jpeg", "image/png", "image/webp", "image/gif")
MAX_AD_IMAGE_BYTES = 1_500_000  # per banner; Telegram photos are normally far smaller
_AD_KEY = "own_ad_"          # + slot  -> the HTML shown in that slot
_AD_IMG_KEY = "own_ad_img_"  # + slot  -> {"ct": mime type, "b64": image data}
_ads_cache = {"t": 0.0}

# --- the page-3 top VIDEO (sent to the bot like a photo: /ads_p30) ---------------------------------
# The video itself lives in its own MongoDB collection (raw bytes, not base64) so it never bloats the
# bot-settings document; only a tiny info record (type, version, link) sits in the settings.
AD_VIDEO_TYPES = ("video/mp4", "video/webm", "video/quicktime")
MAX_AD_VIDEO_BYTES = 10_000_000   # ~10 MB per video - a short clip loads fast on a phone
_VID_META_KEY = "own_ad_vid_"     # + slot -> {"ct", "ts", "size", "link"}
_VID_COLL = "own_ad_videos"       # {_id: slot, ct, ts, data: bytes}
_VIDEO_META = {}                  # slot -> info record (filled by refresh_ads)
_VIDEO_CACHE = {}                 # slot -> (ts, content_type, bytes) kept in memory while serving


async def refresh_ads(force=False):
    """Load the ads saved with the bot commands into memory (cached for 20 seconds). Never raises."""
    if not force and time.time() - _ads_cache["t"] < 20:
        return
    try:
        from database.users_chats_db import db
        from utils import temp
        if not temp.ME:
            return
        import asyncio
        values = await asyncio.gather(*[db.get_bot_setting(temp.ME, _AD_KEY + k, "") for k in AD_SLOTS])
        for k, v in zip(AD_SLOTS, values):
            if isinstance(v, str) and v.strip():
                _DB_ADS[k] = v.strip()
            else:
                _DB_ADS.pop(k, None)
        vmeta = await asyncio.gather(*[db.get_bot_setting(temp.ME, _VID_META_KEY + k, None) for k in VIDEO_SLOTS])
        for k, m in zip(VIDEO_SLOTS, vmeta):
            if isinstance(m, dict) and m.get("ts"):
                _VIDEO_META[k] = m
            else:
                _VIDEO_META.pop(k, None)
                _VIDEO_CACHE.pop(k, None)
        _ads_cache["t"] = time.time()
    except Exception as e:
        logger.warning(f"[OWN-SHORT] could not read the saved ads: {e}")


async def set_ad(slot, html_code, image=None):
    """Save the HTML for a slot. image = (mime_type, bytes) when a banner was uploaded (else None,
    which also removes an older uploaded banner)."""
    if slot not in AD_SLOTS:
        raise ValueError("unknown slot")
    from database.users_chats_db import db
    from utils import temp
    if image:
        ct, data = image
        if ct not in AD_IMAGE_TYPES:
            raise ValueError("only JPG, PNG, WEBP or GIF images are allowed")
        if len(data) > MAX_AD_IMAGE_BYTES:
            raise ValueError("image is too big (max 1.5 MB) - send it as a normal photo, not as a file")
        await db.update_bot_setting(temp.ME, _AD_IMG_KEY + slot, {"ct": ct, "b64": base64.b64encode(data).decode()})
    else:
        await db.update_bot_setting(temp.ME, _AD_IMG_KEY + slot, None)
    await db.update_bot_setting(temp.ME, _AD_KEY + slot, html_code)
    await refresh_ads(force=True)


async def clear_ad(slot):
    """Remove what a bot command saved in a slot (an OWN_AD_* env var / the ADS dict then shows again)."""
    if slot not in AD_SLOTS:
        raise ValueError("unknown slot")
    from database.users_chats_db import db
    from utils import temp
    await db.update_bot_setting(temp.ME, _AD_KEY + slot, "")
    await db.update_bot_setting(temp.ME, _AD_IMG_KEY + slot, None)
    await refresh_ads(force=True)


async def get_ad_image(slot):
    from database.users_chats_db import db
    from utils import temp
    if not temp.ME:
        return None
    img = await db.get_bot_setting(temp.ME, _AD_IMG_KEY + slot, None)
    return img if isinstance(img, dict) and img.get("b64") else None


def ad_sources():
    """{'p2_top': 'bot' | 'env/file' | None, ...} - where each slot's ad comes from."""
    out = {}
    for k in AD_SLOTS:
        if _DB_ADS.get(k):
            out[k] = "bot"
        elif (os.environ.get("OWN_AD_" + k.upper(), "") or ADS.get(k, "") or "").strip():
            out[k] = "env/file"
        else:
            out[k] = None
    return out


def _vid_coll():
    from database.users_chats_db import db
    base = (getattr(db, "_dbs", None) or [None])[0] or db.db
    return base[_VID_COLL]


async def set_video(slot, content_type, data, link=""):
    """Save the video for a slot (replaces an older one) and make it live."""
    if slot not in VIDEO_SLOTS:
        raise ValueError("this slot cannot play a video")
    if content_type not in AD_VIDEO_TYPES:
        content_type = "video/mp4"
    if len(data) > MAX_AD_VIDEO_BYTES:
        raise ValueError(f"video is too big (max {MAX_AD_VIDEO_BYTES // 1_000_000} MB) - send a shorter / smaller clip")
    from database.users_chats_db import db
    from utils import temp
    ts = int(time.time())
    await _vid_coll().replace_one({"_id": slot}, {"_id": slot, "ct": content_type, "ts": ts, "data": bytes(data)}, upsert=True)
    await db.update_bot_setting(temp.ME, _VID_META_KEY + slot, {"ct": content_type, "ts": ts, "size": len(data), "link": link or ""})
    _VIDEO_CACHE.pop(slot, None)
    await refresh_ads(force=True)


async def clear_video(slot):
    """Remove the video of a slot (a photo / banner saved in the same slot then shows again)."""
    if slot not in VIDEO_SLOTS:
        raise ValueError("unknown slot")
    from database.users_chats_db import db
    from utils import temp
    await db.update_bot_setting(temp.ME, _VID_META_KEY + slot, None)
    try:
        await _vid_coll().delete_one({"_id": slot})
    except Exception as e:
        logger.warning(f"[OWN-SHORT] could not delete the saved video: {e}")
    _VIDEO_CACHE.pop(slot, None)
    _VIDEO_META.pop(slot, None)
    await refresh_ads(force=True)


async def get_video(slot):
    """-> (content_type, bytes) of the saved video, or None."""
    meta = _VIDEO_META.get(slot)
    if not meta:
        return None
    cached = _VIDEO_CACHE.get(slot)
    if cached and cached[0] == meta.get("ts"):
        return cached[1], cached[2]
    doc = await _vid_coll().find_one({"_id": slot})
    if not doc or not doc.get("data"):
        return None
    data = bytes(doc["data"])
    ct = doc.get("ct") if doc.get("ct") in AD_VIDEO_TYPES else "video/mp4"
    _VIDEO_CACHE.clear()
    _VIDEO_CACHE[slot] = (doc.get("ts"), ct, data)
    return ct, data


def video_info():
    """{'p3_top': {'size': bytes, 'link': ..., 'ts': ...}} for the slots that have a video."""
    return {k: dict(v) for k, v in _VIDEO_META.items()}


# ============================================================================
# 9) OUTSIDE SHORTENER HEALTH  (a "circuit breaker" for auto mode)
#    - the link it makes is tested in the background (at most once a minute)
#    - if its page does not answer in OWN_SHORT_SLOW_SECONDS, or its API fails / is slow,
#      auto mode gives users the Goflix pages instead
#    - while it is "bad", its home page is tested every OWN_SHORT_PROBE_EVERY seconds and
#      the bot goes back to it as soon as it answers fast again
# ============================================================================
_ext = {"bad": False, "since": 0.0, "why": "", "ms": None, "last_probe": 0.0, "watcher": None}
_BAD_STATUS = {502, 504, 520, 521, 522, 523, 524}
_UA = {"User-Agent": "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Mobile Safari/537.36"}
_BAD_MAX_SECONDS = 3600          # safety: never stay on "bad" longer than this without a new test


def external_is_ok():
    if _ext["bad"] and time.time() - _ext["since"] > _BAD_MAX_SECONDS:
        _ext["bad"] = False
    return not _ext["bad"]


def _domain_url():
    try:
        from info import VERIFY_SHORTLINK_URL
        base = (VERIFY_SHORTLINK_URL or "").strip()
    except Exception:
        base = ""
    if not base:
        return ""
    return base if base.startswith("http") else "https://" + base


async def probe_page(url):
    """Open a page the way a user's phone would. -> (ok, milliseconds, note)"""
    t0 = time.monotonic()
    try:
        timeout = aiohttp.ClientTimeout(total=SLOW_SECONDS)
        async with aiohttp.ClientSession(timeout=timeout, headers=_UA) as session:
            async with session.get(url, allow_redirects=True) as resp:
                await resp.content.read(2048)
                status = resp.status
    except Exception as e:
        return False, int((time.monotonic() - t0) * 1000), type(e).__name__ or "error"
    ms = int((time.monotonic() - t0) * 1000)
    ok = status not in _BAD_STATUS and ms <= SLOW_SECONDS * 1000
    return ok, ms, f"HTTP {status}"


def mark_external_bad(why):
    if not _ext["bad"]:
        logger.warning(f"[OWN-SHORT] outside shortener is slow or down ({why}) - Goflix pages are used until it recovers")
    _ext.update(bad=True, since=time.time(), why=why)
    w = _ext["watcher"]
    if w is None or w.done():
        try:
            _ext["watcher"] = asyncio.get_running_loop().create_task(_watch_recovery())
        except RuntimeError:
            pass


def mark_external_ok(ms=None):
    if _ext["bad"]:
        logger.info("[OWN-SHORT] outside shortener is fast again - using it again")
    _ext.update(bad=False, why="", ms=ms if ms is not None else _ext["ms"])


async def _watch_recovery():
    try:
        while _ext["bad"]:
            await asyncio.sleep(PROBE_EVERY)
            url = _domain_url()
            if not url:
                mark_external_ok()
                return
            ok, ms, _ = await probe_page(url)
            _ext["ms"] = ms
            if ok:
                mark_external_ok(ms)
                return
    except Exception as e:
        logger.warning(f"[OWN-SHORT] recovery check stopped: {e}")


async def _probe_link(url):
    try:
        ok, ms, note = await probe_page(url)
        _ext["ms"] = ms
        if not ok:
            mark_external_bad(f"its link answered '{note}' in {ms} ms")
    except Exception as e:
        logger.warning(f"[OWN-SHORT] link check failed: {e}")


def note_external_result(short_url, api_seconds):
    """utils.get_token calls this after the outside shortener made a link (took api_seconds)."""
    if api_seconds > SLOW_SECONDS:
        return mark_external_bad(f"its API needed {api_seconds:.1f} s")
    now = time.time()
    if _ext["bad"] or now - _ext["last_probe"] < 60:
        return
    _ext["last_probe"] = now
    try:
        asyncio.get_running_loop().create_task(_probe_link(short_url))     # in the background - nobody waits for it
    except RuntimeError:
        pass


async def check_external_now():
    """/own_shortener check -> (ok, ms, note, url)"""
    url = _domain_url()
    if not url:
        return False, 0, "no outside shortener is set", ""
    ok, ms, note = await probe_page(url)
    _ext["ms"] = ms
    if ok:
        mark_external_ok(ms)
    else:
        mark_external_bad(f"home page answered '{note}' in {ms} ms")
    return ok, ms, note, url


def external_status_text():
    if _ext["bad"]:
        since = datetime.fromtimestamp(_ext["since"]).strftime("%H:%M")
        return f"SLOW / DOWN since {since} ({_ext['why']}) - Goflix pages are used until it is fast again"
    if _ext["ms"] is not None:
        return f"OK (last test {_ext['ms']} ms)"
    return "OK (not tested yet)"
