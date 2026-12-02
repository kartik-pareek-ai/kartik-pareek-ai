#!/usr/bin/env python3
"""
GitHub profile card renderer.

Generates animated SVG cards into profile/cards/ plus README.md.

Every card is a self-contained SVG that works inside GitHub's image
sandbox: no JavaScript, only an inline <style> block with CSS keyframes,
SMIL-free motion (CSS offset-path / transforms), fonts subset with
fontTools and embedded as base64 WOFF data URLs, brand logos from
profile/icons.json, all text XML-escaped.

Animations are wrapped in `@media (prefers-reduced-motion: no-preference)`
and omitted entirely when STATIC=1 is set (renders the final frame).

Usage:
    GITHUB_TOKEN=... python profile/render.py          # live data
    STATIC=1 python profile/render.py                  # static final frames
    python profile/render.py                           # sample-data fallback
"""

import base64
import io
import json
import math
import os
import random
import re
import sys
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CARDS_DIR = ROOT / "profile" / "cards"
ICONS_PATH = ROOT / "profile" / "icons.json"
ICONS = json.loads(ICONS_PATH.read_text(encoding="utf-8"))
STATIC = os.environ.get("STATIC", "") == "1"
USER = "kartik-pareek-ai"
LOGIN = "kartikpareekai"
UA = {"User-Agent": "Mozilla/5.0 (compatible; profile-cards/1.0)"}

# ---------------------------------------------------------------- palette --
CARD = "#0F1012"
BORDER = "#26292E"
TXT = "#F3EEF6"
MUT = "#A29CA4"
TANGERINE = "#FF8A3D"
BUTTER = "#FFD45C"
SAGE = "#8FD694"
BLUSH = "#FF9EB7"
HEAT = ["#1C1E22", "#2E4429", "#4C7A38", "#8FD694", "#FFD45C", "#FF8A3D"]
SOLIDS = [TANGERINE, BLUSH, SAGE, BUTTER]
DARK_INK = "#191410"

ACCENT = TANGERINE

random.seed(20261202)


def esc(s):
    return (
        str(s)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def clamp(v, lo=0.0, hi=1.0):
    return max(lo, min(hi, v))


def shade(hex_color, f):
    """f<1 darkens toward black, f>1 lightens toward white."""
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i : i + 2], 16) for i in (0, 2, 4))
    if f <= 1:
        r, g, b = r * f, g * f, b * f
    else:
        t = f - 1
        r, g, b = r + (255 - r) * t, g + (255 - g) * t, b + (255 - b) * t
    return "#%02X%02X%02X" % (int(clamp(r / 255) * 255), int(clamp(g / 255) * 255), int(clamp(b / 255) * 255))


def lum(hex_color):
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i : i + 2], 16) / 255 for i in (0, 2, 4))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def ink_for(bg):
    return DARK_INK if lum(bg) > 0.55 else TXT


def logo_color(name):
    """Brand colour, darkened when it would vanish on the cream ball."""
    d = ICONS.get(name, {})
    c = d.get("color", "#FFFFFF")
    if lum(c) > 0.72:
        c = shade(c, 0.45)
    return c


def icon(name, x, y, size, color=None):
    d = ICONS.get(name, {}).get("d", "")
    if not d:
        return ""
    col = color or ICONS[name].get("color", TXT)
    return (
        f'<path d="{d}" fill="{col}" '
        f'transform="translate({x:.2f},{y:.2f}) scale({size / 24:.4f})"/>'
    )


def icon_centered(name, cx, cy, size, color=None):
    return icon(name, cx - size / 2, cy - size / 2, size, color)


def http_get(url, timeout=25, headers=None):
    req = urllib.request.Request(url, headers={**UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


# ------------------------------------------------------------------ fonts --
FONT_URLS = {
    "bric": "https://cdn.jsdelivr.net/npm/@fontsource/bricolage-grotesque@5/files/bricolage-grotesque-latin-500-normal.woff",
    "bricb": "https://cdn.jsdelivr.net/npm/@fontsource/bricolage-grotesque@5/files/bricolage-grotesque-latin-700-normal.woff",
    "briceb": "https://cdn.jsdelivr.net/npm/@fontsource/bricolage-grotesque@5/files/bricolage-grotesque-latin-800-normal.woff",
    "fmono": "https://cdn.jsdelivr.net/npm/@fontsource/fragment-mono@5/files/fragment-mono-latin-400-normal.woff",
}

_font_bytes = {}
_font_objs = {}
_font_metrics = {}


def load_font(key):
    if key not in _font_bytes:
        _font_bytes[key] = http_get(FONT_URLS[key], timeout=40)
    return _font_bytes[key]


def font_obj(key):
    # always fresh: subsetting mutates the font, and we measure with it too
    from fontTools.ttLib import TTFont

    return TTFont(io.BytesIO(load_font(key)))


def font_metrics(key):
    """Return (cmap, hmtx, upm) for measuring."""
    if key not in _font_metrics:
        f = font_obj(key)
        cmap = f.getBestCmap()
        hmtx = f["hmtx"]
        upm = f["head"].unitsPerEm
        notdef = f.getGlyphOrder()[0]
        _font_metrics[key] = (cmap, hmtx, upm, notdef)
    return _font_metrics[key]


def measure(text, key, size):
    """Advance width of text in px using the font's hhea/hmtx data."""
    cmap, hmtx, upm, notdef = font_metrics(key)
    w = 0.0
    for ch in text:
        g = cmap.get(ord(ch), notdef)
        w += hmtx[g][0]
    return w / upm * size


def subset_b64(key, chars):
    """Subset font to exactly `chars`, return base64 WOFF payload."""
    from fontTools import subset

    f = font_obj(key)
    opts = subset.Options()
    opts.flavor = "woff"
    opts.hinting = False
    opts.name_IDs = [0, 1, 2, 3, 4, 5, 6]
    opts.name_languages = [0x409]
    ss = subset.Subsetter(options=opts)
    ss.populate(text="".join(sorted(set(chars))))
    ss.subset(f)
    buf = io.BytesIO()
    f.save(buf)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def fonts_css_for(svg_text):
    """Find font-family keys used and emit @font-face rules subset to the
    characters that actually appear inside <text> elements."""
    used = set(re.findall(r'font-family="(bricb|briceb|bric|fmono)"', svg_text))
    if not used:
        return ""
    texts = re.findall(r"<text\b[^>]*>(.*?)</text>", svg_text, re.S)
    chars = set()
    for t in texts:
        t = re.sub(r"<[^>]+>", "", t)
        chars.update(t)
    chars.update("0123456789")  # always keep digits for safety
    out = []
    for key in sorted(used):
        b64 = subset_b64(key, "".join(chars))
        out.append(
            "@font-face{font-family:'%s';src:url(data:font/woff;base64,%s) format('woff');font-weight:400;font-style:normal;}"
            % (key, b64)
        )
    return "\n".join(out)


# ------------------------------------------------------------- svg helpers --
def T(x, y, s, size=15, fam="bric", fill=TXT, anchor="start", weight=None,
      spacing=None, opacity=1.0, extra=""):
    if weight == "b":
        fam = "bricb"
    elif weight == "eb":
        fam = "briceb"
    fa = f' font-weight="{weight}"' if weight in ("400", "700", "800") else ""
    sp = f' letter-spacing="{spacing}"' if spacing else ""
    op = f' opacity="{opacity}"' if opacity != 1.0 else ""
    return (
        f'<text x="{x:.2f}" y="{y:.2f}" font-family="{fam}" font-size="{size}"'
        f'{fa}{sp} fill="{fill}" text-anchor="{anchor}"{op} {extra}>'
        f"{esc(s)}</text>"
    )


def card_frame(w, h, rx=18):
    return (
        f'<rect x="0.75" y="0.75" width="{w - 1.5}" height="{h - 1.5}" rx="{rx}" '
        f'fill="{CARD}" stroke="{BORDER}" stroke-width="1.5"/>'
    )


def svg_open(w, h, title):
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" '
        f'viewBox="0 0 {w} {h}" role="img" aria-label="{esc(title)}">'
    )


def svg_close():
    return "</svg>"


BASE_CSS = (
    ".tb{transform-box:fill-box;transform-origin:center;}"
    # final-frame defaults for animated-only states (overridden by keyframes)
    ".twr{opacity:0}.twr.tw0{opacity:1}"
    ".msgt{opacity:0}.sweep{opacity:0}.scanOp{opacity:0}"
    ".item{offset-rotate:0deg;offset-anchor:center;transform-box:fill-box;transform-origin:center}"
)


def make_svg(w, h, title, defs, body, anim_css=""):
    style = BASE_CSS
    if anim_css and not STATIC:
        style += "\n@media (prefers-reduced-motion:no-preference){\n" + anim_css + "\n}"
    # fonts embedded after we know which families the body uses
    probe = svg_open(w, h, title) + "<style>" + style + "</style>" + defs + body + svg_close()
    fcss = fonts_css_for(probe)
    style_full = BASE_CSS + "\n" + fcss
    if anim_css and not STATIC:
        style_full += "\n@media (prefers-reduced-motion:no-preference){\n" + anim_css + "\n}"
    return (
        svg_open(w, h, title)
        + "<style>"
        + style_full
        + "</style>"
        + defs
        + body
        + svg_close()
    )


# ------------------------------------------------------------ data: github --
SAMPLE_GH = {
    "login": USER,
    "name": "Kartik Pareek",
    "avatarUrl": "",
    "followers": 137,
    "stars": 42,
    "repos": 24,
    "contributedTo": 11,
    "commits": 486,
    "prs": 57,
    "issues": 39,
    "yearContrib": 1284,
    "ageYears": 1,
    "sample": True,
    "calendar": [],
    "monthly": [22, 41, 35, 58, 47, 63, 71, 55, 82, 66, 74, 91],
    "languages": [("Python", 34.2), ("JavaScript", 21.8), ("TypeScript", 12.4),
                  ("Rust", 9.6), ("HTML", 8.1), ("CSS", 7.3), ("Kotlin", 6.6)],
}


def gql(query, variables=None, token=None):
    payload = {"query": query}
    if variables:
        payload["variables"] = variables
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=json.dumps(payload).encode(),
        headers={
            "Content-Type": "application/json",
            "Authorization": "bearer " + (token or ""),
            "User-Agent": "profile-cards",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=40) as r:
        data = json.loads(r.read())
    if data.get("errors"):
        raise RuntimeError(str(data["errors"])[:300])
    return data["data"]


def github_data(token):
    today = date.today()
    frm = (today - timedelta(days=364)).isoformat() + "T00:00:00Z"
    to = (today + timedelta(days=1)).isoformat() + "T00:00:00Z"
    q = """
    query($login:String!,$from:DateTime!,$to:DateTime!){
      user(login:$login){
        login name avatarUrl databaseId
        followers{totalCount}
        repositories(first:100,orderBy:{field:STARGAZERS,direction:DESC}){
          totalCount
          nodes{ name isFork stargazerCount createdAt
                 primaryLanguage{name} }
        }
        repositoriesContributedTo(first:1,contributionTypes:[COMMIT,ISSUE,PULL_REQUEST,REPOSITORY]){totalCount}
        contributionsCollection(from:$from,to:$to){
          contributionCalendar{weeks{contributionDays{date contributionCount}}}
          totalCommitContributions
          totalIssueContributions
          totalPullRequestReviewContributions
          restrictedContributionsCount
        }
      }
    }"""
    v = gql(q, {"login": USER, "from": frm, "to": to}, token)["user"]

    # PR count via search (separate, tolerant)
    prs = 0
    try:
        sq = 'query{search(query:"author:%s is:pr",type:ISSUE,first:1){issueCount}}' % USER
        prs = gql(sq, token=token)["search"]["issueCount"]
    except Exception:
        prs = 0

    repos = v["repositories"]["nodes"]
    stars = sum(r.get("stargazerCount") or 0 for r in repos)
    contrib = v["repositoriesContributedTo"]["totalCount"]
    cc = v["contributionsCollection"]

    days = []
    for wk in cc["contributionCalendar"]["weeks"]:
        for d in wk.get("contributionDays", wk.get("days", [])):
            days.append({"date": d["date"], "count": d["contributionCount"]})
    days.sort(key=lambda d: d["date"])

    # languages by bytes via REST (GraphQL Language has no size field)
    lang_bytes = {}
    if token:
        for r in repos[:18]:
            try:
                req = urllib.request.Request(
                    f"https://api.github.com/repos/{USER}/{r['name']}/languages",
                    headers={"Authorization": "bearer " + token,
                             "Accept": "application/vnd.github+json",
                             "User-Agent": "profile-cards"},
                )
                with urllib.request.urlopen(req, timeout=15) as resp:
                    for ln, size in json.loads(resp.read()).items():
                        lang_bytes[ln] = lang_bytes.get(ln, 0) + size
            except Exception:
                continue
    if not lang_bytes:
        for r in repos:
            pl = (r.get("primaryLanguage") or {}).get("name")
            if pl:
                lang_bytes[pl] = lang_bytes.get(pl, 0) + 1
    total_b = sum(lang_bytes.values()) or 1
    langs = sorted(
        ((n, 100.0 * b / total_b) for n, b in lang_bytes.items()),
        key=lambda x: -x[1],
    )[:8]

    # monthly commits (last 12 months) from calendar
    monthly = [0] * 12
    cutoff = today.replace(day=1)
    months = []
    for i in range(12):
        m = (cutoff.month - i - 1) % 12 + 1
        y = cutoff.year - (1 if cutoff.month - i - 1 < 0 else 0)
        months.append((y, m))
    months.reverse()
    for d in days:
        try:
            dt = datetime.strptime(d["date"], "%Y-%m-%d").date()
        except Exception:
            continue
        for i, (y, m) in enumerate(months):
            if dt.year == y and dt.month == m:
                monthly[i] += d["count"]

    # account age from earliest repo
    created = [r["createdAt"] for r in repos if r.get("createdAt")]
    age = 0
    if created:
        first = min(created)
        try:
            fd = datetime.strptime(first[:10], "%Y-%m-%d").date()
            age = max(1, round((today - fd).days / 365.25, 1))
        except Exception:
            pass

    year_sum = sum(d["count"] for d in days if d["date"] >= (today - timedelta(days=365)).isoformat())
    commits = cc["totalCommitContributions"] + cc.get("restrictedContributionsCount", 0)

    return {
        "login": v["login"],
        "name": v.get("name") or "Kartik Pareek",
        "avatarUrl": v.get("avatarUrl") or "",
        "followers": v["followers"]["totalCount"],
        "stars": stars,
        "repos": v["repositories"]["totalCount"],
        "contributedTo": contrib,
        "commits": commits,
        "prs": prs,
        "issues": cc["totalIssueContributions"] + cc["totalPullRequestReviewContributions"],
        "yearContrib": year_sum,
        "ageYears": age or 1,
        "sample": False,
        "calendar": days,
        "monthly": monthly,
        "languages": langs or SAMPLE_GH["languages"],
    }


# ---------------------------------------------------------- data: platforms --
SAMPLE_CODING = {
    "LeetCode": {"solved": 0, "rating": None, "url": "https://leetcode.com/u/kartikkparik/"},
    "CodeChef": {"solved": 0, "rating": None, "url": "https://www.codechef.com/users/kartikpareekai"},
    "GeeksforGeeks": {"solved": 0, "rating": None, "url": "https://www.geeksforgeeks.org/profile/kartikpareekai"},
    "HackerRank": {"solved": 0, "rating": None, "url": "https://www.hackerrank.com/profile/kartikpare0"},
}


def _lc_query(query):
    payload = json.dumps({"query": query}).encode()
    req = urllib.request.Request(
        "https://leetcode.com/graphql",
        data=payload,
        headers={"Content-Type": "application/json", "User-Agent": UA["User-Agent"]},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=25) as r:
        return json.loads(r.read())


def fetch_leetcode():
    q = ('query{matchedUser(username:"kartikkparik"){'
         "submitStatsGlobal{acSubmissionNum{difficulty count}}}}")
    d = _lc_query(q)
    mu = (d.get("data") or {}).get("matchedUser") or {}
    rows = (mu.get("submitStatsGlobal") or {}).get("acSubmissionNum") or []
    solved = next((r["count"] for r in rows if r.get("difficulty") == "All"), 0)
    rating = None
    try:
        d2 = _lc_query('query{matchedUser(username:"kartikkparik"){userContestRanking{rating}}}')
        rating = ((d2.get("data", {}).get("matchedUser") or {})
                  .get("userContestRanking") or {}).get("rating")
    except Exception:
        pass
    return {"solved": int(solved or 0), "rating": rating,
            "url": "https://leetcode.com/u/kartikkparik/"}


def _scrape_first(patterns, text):
    for p in patterns:
        m = re.search(p, text, re.I)
        if m:
            try:
                return int(m.group(1).replace(",", ""))
            except Exception:
                continue
    return None


def fetch_codechef():
    html = http_get("https://www.codechef.com/users/kartikpareekai", timeout=25).decode("utf-8", "ignore")
    solved = _scrape_first(
        [r'"(?:problemsSolved|solved|total_problems)"\s*:\s*"?(\d+)"?',
         r"(\d[\d,]*)\s*problems?\s*solved"],
        html)
    rating = _scrape_first([r'"rating"\s*:\s*"?(\d+)"?', r"Rating[:\s]+(\d[\d,]*)"], html)
    return {"solved": solved or 0, "rating": rating,
            "url": "https://www.codechef.com/users/kartikpareekai"}


def fetch_gfg():
    html = http_get("https://www.geeksforgeeks.org/profile/kartikpareekai", timeout=25).decode("utf-8", "ignore")
    solved = _scrape_first(
        [r'"(?:problemsSolved|solvedCount|totalSolved)"\s*:\s*"?(\d+)"?',
         r"(\d[\d,]*)\s*(?:problems|questions)\s*solved"],
        html)
    rating = _scrape_first([r'"(?:rating|score)"\s*:\s*"?(\d+)"?'], html)
    return {"solved": solved or 0, "rating": rating,
            "url": "https://www.geeksforgeeks.org/profile/kartikpareekai"}


def fetch_hackerrank():
    html = http_get("https://www.hackerrank.com/profile/kartikpare0", timeout=25).decode("utf-8", "ignore")
    solved = _scrape_first(
        [r'"(?:solved|problemsSolved|totalSolved)"\s*:\s*"?(\d+)"?',
         r"(\d[\d,]*)\s*(?:problems|challenges)\s*solved"],
        html)
    rating = _scrape_first([r'"rating"\s*:\s*"?(\d+)"?', r"(\d[\d,]*)\s*stars?"], html)
    return {"solved": solved or 0, "rating": rating,
            "url": "https://www.hackerrank.com/profile/kartikpare0"}


def fetch_coding():
    out = dict(SAMPLE_CODING)
    for name, fn in [("LeetCode", fetch_leetcode), ("CodeChef", fetch_codechef),
                     ("GeeksforGeeks", fetch_gfg), ("HackerRank", fetch_hackerrank)]:
        try:
            out[name] = fn()
        except Exception:
            out[name] = dict(SAMPLE_CODING[name])
    return out


# ------------------------------------------------------- data: achievements --
SAMPLE_ACH = [
    ("Pull Shark", "bronze"), ("Quickdraw", "bronze"), ("YOLO", "bronze"),
    ("Pair Extraordinaire", "silver"), ("Starstruck", "silver"),
    ("Galaxy Brain", "gold"), ("Arctic Code Vault Contributor", "silver"),
]
TIER_COLORS = {"bronze": "#CD7F32", "silver": "#C7C9CE", "gold": "#FFD45C",
               "platinum": "#E8E6E3"}


def scrape_achievements():
    """Returns (achievements, is_sample)."""
    try:
        html = http_get(f"https://github.com/{USER}?tab=achievements", timeout=30).decode("utf-8", "ignore")
        found = []
        # achievements are embedded as JSON-ish objects with name/tier
        for m in re.finditer(r'"name"\s*:\s*"([^"]{3,60})"[^{}]{0,400}?"tier"\s*:\s*"(bronze|silver|gold|platinum)"', html):
            found.append((m.group(1), m.group(2)))
        for m in re.finditer(r'"tier"\s*:\s*"(bronze|silver|gold|platinum)"[^{}]{0,400}?"name"\s*:\s*"([^"]{3,60})"', html):
            found.append((m.group(2), m.group(1)))
        # de-dupe preserve order
        seen, res = set(), []
        for n, t in found:
            if n not in seen:
                seen.add(n)
                res.append((n, t))
        if res:
            return res, False
    except Exception:
        pass
    return SAMPLE_ACH, True


# ---------------------------------------------------------------- avatar ---
_avatar_jpeg_b64 = None
_avatar_colors = None


def fetch_avatar(url):
    """Download avatar, return (jpeg_b64, list_of_tile_colors_20x20)."""
    global _avatar_jpeg_b64, _avatar_colors
    if _avatar_jpeg_b64 is not None:
        return _avatar_jpeg_b64, _avatar_colors
    try:
        from PIL import Image

        raw = http_get(url, timeout=30)
        im = Image.open(io.BytesIO(raw)).convert("RGB")
        im = im.resize((200, 200), Image.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=85)
        _avatar_jpeg_b64 = base64.b64encode(buf.getvalue()).decode()
        px = im.load()
        cols = []
        for j in range(20):
            for i in range(20):
                cols.append("#%02X%02X%02X" % px[i * 10 + 5, j * 10 + 5])
        _avatar_colors = cols
    except Exception:
        _avatar_jpeg_b64 = ""
        _avatar_colors = ["#3A3D44"] * 400
    return _avatar_jpeg_b64, _avatar_colors


# ------------------------------------------------------------- achievements -
ACH_GLYPHS = {
    "pull": "M4 14h4l2-5 3 8 3-11 2 8h2",          # pulse line
    "star": "M12 3l2.7 5.6 6.1.8-4.5 4.3 1.1 6-5.4-3-5.4 3 1.1-6L3.2 9.4l6.1-.8z",
    "bolt": "M13 2L5 13h5l-1 9 8-11h-5z",
    "code": "M8 7l-5 5 5 5M16 7l5 5-5 5",
    "git": "M6 3a3 3 0 100 6 3 3 0 000-6zm12 12a3 3 0 100 6 3 3 0 000-6zM6 9v3a6 6 0 006 6h3",
    "rocket": "M12 2c3 2 5 6 5 10l-5 4-5-4c0-4 2-8 5-10zM9 14l-4 6 4-1 1-3z",
    "book": "M4 4h7a3 3 0 013 3v13a2 2 0 00-2-2H4zM20 4h-7a3 3 0 00-3 3v13a2 2 0 012-2h8z",
    "chart": "M4 20V10m6 10V4m6 16v-7m4 7H2",
    "trophy": "M8 4h8v5a4 4 0 01-8 0zM8 6H4a4 4 0 004 4m8-4h4a4 4 0 01-4 4M12 13v4m-4 3h8",
    "fire": "M12 3c1 3-2 4-2 7a4 4 0 008 0c0-2-1-3-1-3s3 1 3 5a7 7 0 11-14 0c0-5 5-7 6-9z",
    "heart": "M12 20s-7-4.5-9-9a5 5 0 019-3 5 5 0 019 3c-2 4.5-9 9-9 9z",
}


def ach_glyph(name):
    n = name.lower()
    for k, v in ACH_GLYPHS.items():
        if k in n:
            return v
    if any(w in n for w in ("star", "galaxy", "struck")):
        return ACH_GLYPHS["star"]
    if any(w in n for w in ("merge", "pull", "pr ")):
        return ACH_GLYPHS["pull"]
    if any(w in n for w in ("commit", "voyager", "arctic", "pro")):
        return ACH_GLYPHS["git"]
    if any(w in n for w in ("discussion", "pair", "yolo")):
        return ACH_GLYPHS["code"]
    return ACH_GLYPHS["star"]


# ============================================================ card builders ==
LANG_COLORS = {
    "Python": "#FFD45C", "JavaScript": "#FFD45C", "TypeScript": "#8FD694",
    "Rust": "#FF8A3D", "HTML": "#FF9EB7", "CSS": "#FF9EB7", "Kotlin": "#8FD694",
    "Java": "#FF8A3D", "Go": "#8FD694", "C": "#A29CA4", "C++": "#A29CA4",
    "Shell": "#A29CA4", "Dockerfile": "#8FD694", "Ruby": "#FF9EB7",
    "JSON": "#FF9EB7", "Markdown": "#A29CA4", "Bash": "#8FD694",
    "SQL": "#A29CA4", "PostgreSQL": "#8FD694", "SQLite": "#8FD694",
    "MongoDB": "#8FD694", "Flask": "#FFD45C", "React": "#8FD694",
}


def lang_color(name):
    return LANG_COLORS.get(name, "#A29CA4")


def heat_color(c):
    if c <= 0:
        return "#1A1C20"
    idx = 0
    for t in (1, 2, 4, 7, 12, 20):
        if c >= t:
            idx += 1
    return HEAT[min(idx, 5)]

ROLES = ["AI/ML Engineer", "Full-Stack Developer", "Open-Source Builder",
         "Systems & Android Dev"]


def card_header(d, avatar_b64, tile_colors):
    W, H = 1280, 620
    CX, CY = 158, 318          # avatar centre
    R = 100                    # photo radius
    defs = []
    defs.append(
        '<clipPath id="avClip"><circle cx="%d" cy="%d" r="%d"/></clipPath>'
        % (CX, CY, R)
    )
    defs.append(
        '<linearGradient id="ringGrad" x1="0" y1="0" x2="1" y2="1">'
        '<stop offset="0" stop-color="%s"/><stop offset=".5" stop-color="%s"/>'
        '<stop offset="1" stop-color="%s"/></linearGradient>'
        % (TANGERINE, BUTTER, SAGE)
    )
    defs.append(
        '<radialGradient id="haloGlow" cx=".5" cy=".5" r=".5">'
        '<stop offset="0" stop-color="%s" stop-opacity=".5"/>'
        '<stop offset="1" stop-color="%s" stop-opacity="0"/></radialGradient>'
        % (TANGERINE, TANGERINE)
    )

    body = []
    # halo of weekly contribution bars
    weeks = {}
    for day in d["calendar"]:
        try:
            dt = datetime.strptime(day["date"], "%Y-%m-%d").date()
            iso = dt.isocalendar()
            weeks[(iso[0], iso[1])] = weeks.get((iso[0], iso[1]), 0) + day["count"]
        except Exception:
            pass
    wlist = sorted(weeks.items())[-52:]
    if len(wlist) < 52:
        wlist = ([(None, 0)] * (52 - len(wlist))) + wlist
    for i, (_, cnt) in enumerate(wlist):
        a = math.radians(-90 + i * 360 / 52)
        ln = 7 + min(cnt, 45) * 0.62
        x1, y1 = CX + 116 * math.cos(a), CY + 116 * math.sin(a)
        x2, y2 = CX + (116 + ln) * math.cos(a), CY + (116 + ln) * math.sin(a)
        body.append(
            f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
            f'stroke="{heat_color(cnt)}" stroke-width="3" stroke-linecap="round" '
            f'class="halo" style="animation-delay:{-i * 0.11:.2f}s"/>'
        )

    # dashed orbit circle
    body.append(
        f'<circle cx="{CX}" cy="{CY}" r="188" fill="none" stroke="#2A2D33" '
        f'stroke-width="1.2" stroke-dasharray="1 10" class="spinRev"/>'
    )

    # orbiting tech badges (8)
    orbit_tools = ["Python", "React", "Rust", "TypeScript", "Docker",
                   "Linux", "OpenAI", "GitHub"]
    for k, name in enumerate(orbit_tools):
        a = math.radians(k * 45 - 90)
        lx, ly = CX + 188 * math.cos(a), CY + 188 * math.sin(a)
        delay = -(k * 30 / 8)
        body.append(
            f'<g class="orbitG" style="animation-delay:{delay:.2f}s">'
            f'<g transform="translate({lx:.1f},{ly:.1f})">'
            f'<g class="counterG" style="animation-delay:{delay:.2f}s">'
            f'<circle r="19" fill="#16181C" stroke="#33363D" stroke-width="1.5"/>'
            f'{icon_centered(name, 0, 0, 22)}'
            f"</g></g></g>"
        )

    # avatar: pixel tiles -> photo crossfade -> scan -> scatter/rebuild (14s)
    tiles = []
    for j in range(20):
        for i in range(20):
            k = j * 20 + i
            col = tile_colors[k] if k < len(tile_colors) else "#3A3D44"
            gx = (i + j) % 12
            sx = random.uniform(-1, 1) * random.uniform(140, 320)
            sy = random.uniform(-1, 1) * random.uniform(140, 320)
            sr = random.uniform(-260, 260)
            tiles.append(
                f'<rect x="{CX - R + i * 10}" y="{CY - R + j * 10}" width="10.2" '
                f'height="10.2" fill="{col}" class="tb tile" '
                f'style="--sx:{sx:.0f}px;--sy:{sy:.0f}px;--sr:{sr:.0f}deg;'
                f'animation-name:fly{gx}"/>'
            )
    body.append("".join(tiles))
    if avatar_b64:
        body.append(
            f'<image href="data:image/jpeg;base64,{avatar_b64}" x="{CX - R}" '
            f'y="{CY - R}" width="{200}" height="{200}" '
            f'clip-path="url(#avClip)" class="photoOp"/>'
        )
    else:
        body.append(
            f'<circle cx="{CX}" cy="{CY}" r="{R}" fill="#1B1D21" '
            f'clip-path="url(#avClip)"/>'
            + T(CX, CY + 20, "KP", 72, "briceb", MUT, "middle")
        )
    # scan sweep band
    body.append(
        f'<g clip-path="url(#avClip)"><rect x="{CX - 160}" y="{CY - 160}" '
        f'width="60" height="320" fill="url(#scanGrad)" class="scanOp" '
        f'style="transform:rotate(18deg);transform-origin:{CX}px {CY}px"/></g>'
    )
    defs.append(
        '<linearGradient id="scanGrad" x1="0" y1="0" x2="1" y2="0">'
        '<stop offset="0" stop-color="#fff" stop-opacity="0"/>'
        '<stop offset=".5" stop-color="#fff" stop-opacity=".4"/>'
        '<stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient>'
    )

    # gradient ring + rotating highlight arc
    body.append(
        f'<circle cx="{CX}" cy="{CY}" r="110" fill="none" stroke="url(#ringGrad)" '
        f'stroke-width="9"/>'
        f'<circle cx="{CX}" cy="{CY}" r="110" fill="none" stroke="#FFFFFF" '
        f'stroke-width="9" stroke-linecap="round" stroke-dasharray="46 645" '
        f'stroke-opacity=".55" class="spinA"/>'
    )
    # status bubble on ring
    bx, by = CX + 78, CY - 78
    body.append(
        f'<circle cx="{bx}" cy="{by}" r="13" fill="{CARD}" stroke="{SAGE}" '
        f'stroke-width="2"/>'
        f'<circle cx="{bx}" cy="{by}" r="4.5" fill="{SAGE}" class="pulseDot"/>'
    )

    # right column ------------------------------------------------------
    RX = 640
    body.append(T(RX, 128, "~/github $ whoami", 16, "fmono", MUT))
    body.append(T(RX, 208, d["name"], 70, "briceb", TXT))

    # typewriter roles
    ty = 258
    for i, role in enumerate(ROLES):
        w = measure(role, "fmono", 21)
        body.append(
            f'<g class="twr tw{i}"><text x="{RX}" y="{ty + 15}" font-family="fmono" '
            f'font-size="21" fill="{TANGERINE}">{esc(role)}</text>'
            f'<rect class="tb cursor" x="{RX + w + 8:.1f}" y="{ty - 3}" width="11" '
            f'height="24" rx="2" fill="{TANGERINE}"/></g>'
        )
        s, e = i * 25, (i + 1) * 25
    # typewriter keyframes generated in the css block below

    info = [
        ("Jaipur, Rajasthan, India", "pin"),
        ("B.Tech CSE (AI & ML) · Poornima University (2025–2029)", "cap"),
        ("Learning: Agentic AI Systems · Rust & Native Android · DSA", "book"),
    ]
    iy = 322
    for label, ic in info:
        body.append(f'<g transform="translate({RX},{iy - 11}) scale(.9)">'
                    f'<path d="{MINI_ICONS[ic]}" fill="{MUT}"/></g>')
        body.append(T(RX + 26, iy, label, 15, "bric", MUT))
        iy += 30

    # stats row
    stats = [
        (f'{d["followers"]:,}', "Followers"),
        (f'{d["stars"]:,}', "Stars"),
        (f'{d["repos"]:,}', "Repos"),
        (f'{d["yearContrib"]:,}', "Contribs / yr"),
    ]
    sy = 520
    step = (1240 - RX) / 4
    for i, (val, lab) in enumerate(stats):
        x = RX + i * step
        body.append(T(x, sy, val, 30, "bricb", TXT))
        body.append(T(x, sy + 20, lab, 12, "fmono", MUT))
    if d.get("sample"):
        body.append(T(1240, 600, "sample data", 11, "fmono", MUT, "end", opacity=0.6))

    anim = ""
    # per-group tile keyframes
    for g in range(12):
        a = 52 + g * 0.8
        anim += (
            f"@keyframes fly{g}{{0%,46%{{transform:translate(0,0) rotate(0deg);opacity:1}}"
            f"{a:.1f}%,{a + 9:.1f}%{{transform:translate(var(--sx),var(--sy)) rotate(var(--sr));opacity:.9}}"
            f"{a + 21:.1f}%,100%{{transform:translate(0,0) rotate(0deg);opacity:1}}}}\n"
        )
    # tile base hidden? tiles base = assembled (final frame) -> ok
    anim += (
        ".tile{animation-duration:14s;animation-timing-function:cubic-bezier(.5,0,.3,1);animation-iteration-count:infinite}\n"
        "@keyframes photoOp{0%,46%{opacity:1}54%,84%{opacity:0}94%,100%{opacity:1}}\n"
        ".photoOp{animation:photoOp 14s infinite}\n"
        "@keyframes scanOp{0%,6%{transform:translateX(-280px) rotate(18deg);opacity:0}"
        "10%,24%{transform:translateX(60px) rotate(18deg);opacity:1}"
        "32%,100%{transform:translateX(340px) rotate(18deg);opacity:0}}\n"
        ".scanOp{animation:scanOp 14s infinite}\n"
        "@keyframes rot{to{transform:rotate(360deg)}}\n"
        "@keyframes rotRev{to{transform:rotate(-360deg)}}\n"
        ".spinA{animation:rot 6s linear infinite;transform-box:fill-box;transform-origin:center}\n"
        ".spinRev{animation:rotRev 46s linear infinite;transform-box:fill-box;transform-origin:center}\n"
        + f".orbitG{{transform-box:view-box;transform-origin:{CX}px {CY}px;animation:rot 30s linear infinite}}\n"
        + ".counterG{transform-box:fill-box;transform-origin:center;animation:rotRev 30s linear infinite}\n"
        "@keyframes halo{0%,100%{opacity:.45}50%{opacity:1}}\n"
        ".halo{animation:halo 5s ease-in-out infinite}\n"
        "@keyframes pulseDot{0%,100%{opacity:1}50%{opacity:.35}}\n"
        ".pulseDot{animation:pulseDot 1.6s ease-in-out infinite}\n"
        ".cursor{animation:blink .9s steps(1) infinite}\n"
        "@keyframes blink{0%,49%{opacity:1}50%,100%{opacity:0}}\n"
    )
    # typewriter keyframes (4 roles x 24% slots = 96%, 4% idle tail)
    for i in range(4):
        s, e = i * 24, (i + 1) * 24
        anim += (
            f"@keyframes twType{i}{{0%,{s}%,{e}%{{opacity:0;clip-path:inset(-10% 100% -10% 0)}}"
            f"{s + 2}%,{e - 1}%{{opacity:1;clip-path:inset(-10% 0% -10% 0)}}"
            f"{e + 1}%,100%{{opacity:0;clip-path:inset(-10% 100% -10% 0)}}}}\n"
        )
        anim += f".tw{i}{{animation:twType{i} 12s infinite}}\n"

    defs_s = "<defs>" + "".join(defs) + "</defs>"
    body_s = "".join(body)
    return make_svg(W, H, "Kartik Pareek — header", defs_s, body_s, anim)


MINI_ICONS = {
    "pin": "M12 2a7 7 0 00-7 7c0 5.2 7 13 7 13s7-7.8 7-13a7 7 0 00-7-7zm0 9.6A2.6 2.6 0 1112 6.4a2.6 2.6 0 010 5.2z",
    "cap": "M12 2L1 7l11 5 10-4.5V17h2V7L12 2zm-8 8.2v4.6c0 1.4 3.6 2.7 8 2.7s8-1.3 8-2.7v-4.6l-8 3.6-8-3.6z",
    "book": "M12 6.5C10.5 5.4 8.6 5 6 5v13.5c2.6 0 4.5.4 6 1.5 1.5-1.1 3.4-1.5 6-1.5V5c-2.6 0-4.5.4-6 1.5zM6 7.2c1.9.1 3.4.5 4.5 1.1v10.9c-1-.6-2.4-1-4.5-1.1V7.2zm12 0v10.9c-2.1.1-3.5.5-4.5 1.1V8.3c1.1-.6 2.6-1 4.5-1.1z",
}


def card_about(d, avatar_b64):
    W, H = 1280, 660
    msgs = [
        ("left", "who even are you?"),
        ("right", "Kartik — I build ML systems & interfaces that feel alive."),
        ("left", "what are you shipping lately?"),
        ("right", "Aura-AI, drashyam and friends — live on GitHub."),
        ("left", "frontend or backend?"),
        ("right", "Both. React on the surface, Rust & FastAPI underneath."),
        ("left", "current obsession?"),
        ("right", "Agentic AI systems and LLMs that speak Hinglish."),
    ]
    defs = [
        '<clipPath id="miniAv"><circle cx="52" cy="64" r="24"/></clipPath>',
    ]
    body = []
    # header
    body.append(
        f'<rect x="28" y="28" width="{W - 56}" height="76" rx="16" fill="#14161A" stroke="{BORDER}"/>'
    )
    if avatar_b64:
        body.append(
            f'<image href="data:image/jpeg;base64,{avatar_b64}" x="28" y="40" width="48" height="48" '
            f'clip-path="url(#miniAv)"/>'
        )
    else:
        body.append(f'<circle cx="52" cy="64" r="24" fill="#1B1D21"/>'
                    + T(52, 71, "KP", 20, "bricb", MUT, "middle"))
    body.append(
        f'<circle cx="70" cy="86" r="7" fill="{SAGE}" stroke="#14161A" stroke-width="3"/>'
    )
    body.append(T(88, 62, "Kartik Pareek", 21, "briceb", TXT))
    body.append(T(88, 84, "online · usually replies in a commit", 13, "fmono", MUT))
    body.append(T(88, 104, "github.com/" + USER, 12, "fmono", "#5C5F66"))

    # chat
    SLOT = 100 / 8  # percent of 22s per message
    anim = ""
    y = 168
    rowh = 56
    maxw = W - 160
    for i, (side, text) in enumerate(msgs):
        tw = min(measure(text, "bric", 15) + 34, maxw)
        if side == "left":
            bx = 56
            fill, ink = "#1E2126", TXT
        else:
            bx = W - 56 - tw
            fill, ink = TANGERINE, DARK_INK
        tail = (
            f'<path d="M{bx + (14 if side=="left" else tw - 14)} {y + 34} '
            f'l{"-10" if side=="left" else "10"} 8 h{"20" if side=="left" else "-20"} z" '
            f'fill="{fill}"/>'
        )
        s0 = i * SLOT
        pop = s0 + 3.6
        body.append(
            f'<g class="msgb mb{i}">{tail}'
            f'<rect x="{bx}" y="{y}" width="{tw:.1f}" height="34" rx="13" fill="{fill}"/>'
            f'{T(bx + 17, y + 22, text, 15, "bric", ink)}</g>'
        )
        # typing indicator
        td = ""
        for k in range(3):
            td += (f'<circle cx="{bx + 22 + k * 14}" cy="{y + 17}" r="4" fill="{ink if side=="right" else MUT}" '
                   f'class="tdot" style="animation-delay:{k * 0.15}s"/>')
        tbody = (
            f'<g class="msgt mt{i}"><rect x="{bx}" y="{y}" width="64" height="34" rx="13" '
            f'fill="{"#1E2126" if side=="left" else "#E07A2E"}"/>{td}</g>'
        )
        body.append(tbody)
        # keyframes: typing visible s0..pop, bubble pops at pop, all clear at 95%
        anim += (
            f"@keyframes mt{i}{{0%,{s0}%,{pop}%{{opacity:1}}{pop + 2}%,94%,100%{{opacity:0}}}}\n"
            f"@keyframes mb{i}{{0%,{pop}%{{opacity:0;transform:scale(.4)}}"
            f"{pop + 2.5}%{{opacity:1;transform:scale(1.07)}}"
            f"{pop + 4}%{{transform:scale(1)}}94%,100%{{opacity:1;transform:scale(1)}}"
            f"97%,100%{{opacity:0}}}}\n"
            f".msgt{{animation:mt{i} 22s infinite}}.msgb{{animation:mb{i} 22s infinite;"
            f"transform-box:fill-box;transform-origin:bottom center}}\n"
        )
        anim += "@keyframes tdot{0%,100%{transform:translateY(0)}50%{transform:translateY(-5px)}}\n.tdot{animation:tdot .6s ease-in-out infinite}\n"
        y += rowh

    defs_s = "<defs>" + "".join(defs) + "</defs>"
    return make_svg(W, H, "About — chat", defs_s, "".join(body), anim)


def ring_path(cx, cy, rx, ry):
    return (f"M {cx - rx:.1f} {cy} a {rx} {ry} 0 1 0 {2 * rx} 0 "
            f"a {rx} {ry} 0 1 0 {-2 * rx} 0")


TECH_TOOLS = {
    "Languages": ["Python", "C", "C++", "Rust", "Kotlin", "JavaScript",
                  "TypeScript", "SQL", "HTML5", "CSS3", "Bash", "Markdown"],
    "Frontend & Mobile": ["React", "Vite", "Tailwind CSS", "Jetpack Compose",
                          "Android", "Next.js", "Three.js", "Node.js",
                          "Figma", "Canva", "PWA", "Framer"],
    "Backend · AI · Tools": ["FastAPI", "Flask", "MongoDB", "SQLite",
                             "PostgreSQL", "Git", "GitHub", "GitHub Actions",
                             "Docker", "Linux", "Render", "OpenAI"],
}


def card_tech():
    W, H = 1280, 640
    CX, CY = 640, 360
    RINGS = [
        ("Languages", TANGERINE, 540, 108, 16, 1),
        ("Frontend & Mobile", BUTTER, 486, 152, 20, -1),
        ("Backend · AI · Tools", SAGE, 428, 192, 24, 1),
    ]
    tools = TECH_TOOLS
    defs = [
        '<radialGradient id="ballG" cx=".38" cy=".3" r=".9">'
        '<stop offset="0" stop-color="#FFFFFF"/><stop offset=".55" stop-color="#F3E4D4"/>'
        '<stop offset="1" stop-color="#D7AD8E"/></radialGradient>',
        '<radialGradient id="shadowG" cx=".5" cy=".5" r=".5">'
        '<stop offset="0" stop-color="#000" stop-opacity=".4"/>'
        '<stop offset="1" stop-color="#000" stop-opacity="0"/></radialGradient>',
    ]
    body = [T(48, 58, "Tech Stack", 30, "briceb", TXT),
            T(48, 84, "36 tools · three tilted orbits", 14, "fmono", MUT)]
    anim = ""
    anim += (
        "@keyframes orb{from{offset-distance:0%}to{offset-distance:100%}}\n"
        "@keyframes dep{0%{opacity:.32;transform:scale(.74) brightness(.75)}"
        "12%{opacity:.32;transform:scale(.74) brightness(.75)}"
        "37%{opacity:.32;transform:scale(.74) brightness(.75)}"
        "50%{opacity:1;transform:scale(1.12) brightness(1.08)}"
        "62%{opacity:1;transform:scale(1.12) brightness(1.08)}"
        "87%{opacity:.32;transform:scale(.74) brightness(.75)}"
        "100%{opacity:.32;transform:scale(.74) brightness(.75)}}\n"
        ".item{animation:orb var(--dur) linear infinite,dep var(--dur) linear infinite;animation-delay:var(--del),var(--del)}\n"
    )
    for title, color, rx, ry, dur, direction in RINGS:
        path = ring_path(CX, CY, rx, ry)
        # ellipse guide
        body.append(
            f'<ellipse cx="{CX}" cy="{CY}" rx="{rx}" ry="{ry}" fill="none" '
            f'stroke="#26292E" stroke-width="1.5"/>'
            f'<ellipse cx="{CX}" cy="{CY}" rx="{rx}" ry="{ry}" fill="none" '
            f'stroke="{color}" stroke-width="5" stroke-opacity=".1"/>'
        )
        ty = CY - ry - 26
        body.append(T(CX, ty, title.upper(), 13, "fmono", color, "middle", spacing="2"))
        for k, name in enumerate(tools[title]):
            del_s = -(k * dur / 12)
            direction_css = "reverse" if direction < 0 else "normal"
            path_style = (f'offset-path:path(\'{path}\');offset-distance:{k * 100 / 12:.1f}%;'
                          f'animation-direction:{direction_css},{direction_css}')
            body.append(
                f'<g class="item" style="--dur:{dur}s;--del:{del_s:.2f}s;{path_style}">'
                f'<ellipse cx="0" cy="24" rx="17" ry="6" fill="url(#shadowG)"/>'
                f"</g>"
                f'<g class="item" style="--dur:{dur}s;--del:{del_s:.2f}s;{path_style}">'
                f'<circle r="19" fill="url(#ballG)" stroke="#B98F6E" stroke-width="1"/>'
                f'<circle r="19" fill="none" stroke="#8a6a52" stroke-width=".6" opacity=".5"/>'
                f'<ellipse cx="-6" cy="-7" rx="7" ry="4.5" fill="#fff" opacity=".85" transform="rotate(-24)"/>'
                f'{icon_centered(name, -11, -11, 22, logo_color(name))}'
                f"</g>"
            )
    defs_s = "<defs>" + "".join(defs) + "</defs>"
    return make_svg(W, H, "Tech stack — tilted orbits", defs_s, "".join(body), anim)


def iso_bar(cx, fy, w, h, fill_top, fill_left, fill_right):
    """Simple oblique-3D bar: front rect + top parallelogram + right face."""
    dxx, dyy = 13, -8
    yt = fy - h
    s = []
    s.append(f'<polygon points="{cx - w / 2 + dxx},{yt + dyy} {cx + w / 2 + dxx},{yt + dyy} '
             f'{cx + w / 2},{yt} {cx - w / 2},{yt}" fill="{fill_top}"/>')
    s.append(f'<rect x="{cx - w / 2}" y="{yt}" width="{w}" height="{h}" fill="{fill_left}"/>')
    s.append(f'<polygon points="{cx + w / 2},{yt} {cx + w / 2 + dxx},{yt + dyy} '
             f'{cx + w / 2 + dxx},{fy + dyy} {cx + w / 2},{fy}" fill="{fill_right}"/>')
    return "".join(s)


def rank_for(d):
    score = (d["commits"] / 8 + d["prs"] * 1.5 + d["issues"] + d["stars"] * 2.5
             + d["repos"] * 2 + d["followers"] / 6 + d["yearContrib"] / 60
             + d.get("ageYears", 1) * 30)
    for thr, r in [(950, "S"), (700, "A+"), (480, "A"), (320, "A-"),
                   (190, "B+"), (90, "B")]:
        if score >= thr:
            return r
    return "C"


def card_stats_half(d):
    W, H = 630, 430
    defs = [
        '<linearGradient id="barG" x1="0" y1="0" x2="0" y2="1">'
        '<stop offset="0" stop-color="#FFD45C"/><stop offset="1" stop-color="#FF8A3D"/></linearGradient>',
        '<linearGradient id="coinG" x1="0" y1="0" x2="0" y2="1">'
        '<stop offset="0" stop-color="#FFE9A8"/><stop offset=".5" stop-color="#E8B93C"/>'
        '<stop offset="1" stop-color="#8a6d00"/></linearGradient>',
        '<linearGradient id="floorG" x1="0" y1="0" x2="1" y2="0">'
        '<stop offset="0" stop-color="#1B1D21"/><stop offset="1" stop-color="#23262B"/></linearGradient>',
    ]
    body = [T(40, 56, "GitHub Stats", 26, "briceb", TXT),
            T(40, 80, "monthly contributions · last 12 months", 12, "fmono", MUT)]
    monthly = d["monthly"] or [0] * 12
    mx = max(monthly) or 1
    FY = 350
    bx0, step = 62, 31
    _m = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
          "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    cur_m = date.today().month - 1
    names = [_m[(cur_m - (11 - i)) % 12] for i in range(12)]
    # floor
    body.append(f'<rect x="30" y="{FY}" width="440" height="10" rx="3" fill="url(#floorG)"/>')
    anim = "@keyframes grow{from{transform:translateY(60px);opacity:0}to{transform:translateY(0);opacity:1}}\n"
    anim += "@keyframes pop{0%{transform:scale(0)}70%{transform:scale(1.25)}100%{transform:scale(1)}}\n"
    for i, c in enumerate(monthly):
        h = 18 + (math.log1p(c) / math.log1p(mx)) * 160
        cx = bx0 + i * step
        delay = i * 0.07
        body.append(
            f'<g class="tb grow" style="animation-delay:{delay:.2f}s">'
            + iso_bar(cx, FY, 24, h, "#FFD45C", "#FF8A3D", "#C75E1F")
            + "</g>"
        )
        body.append(
            f'<text x="{cx}" y="{FY - h - 14}" font-family="fmono" font-size="11" '
            f'fill="{MUT}" text-anchor="middle" class="tb pop" '
            f'style="animation-delay:{delay + 0.35:.2f}s">{c}</text>'
        )
        body.append(T(cx, FY + 24, names[i], 10, "fmono", MUT, "middle"))
    anim += ".grow{animation:grow .7s cubic-bezier(.2,.8,.3,1) both}\n.pop{animation:pop .5s cubic-bezier(.2,.8,.3,1) both}\n"

    # rank coin
    rank = rank_for(d)
    ccx, ccy = 520, 205
    body.append(
        f'<circle cx="{ccx}" cy="{ccy}" r="86" fill="#1B1D21" stroke="{BORDER}"/>'
        f'<circle cx="{ccx}" cy="{ccy}" r="72" fill="url(#coinG)" stroke="#7a5c00" stroke-width="2"/>'
        f'<circle cx="{ccx}" cy="{ccy}" r="58" fill="none" stroke="#7a5c00" stroke-width="1" stroke-dasharray="3 6"/>'
    )
    body.append(
        f'<g class="coinFlip tb" style="transform-origin:{ccx}px {ccy}px">'
        + T(ccx, ccy + 20, rank, 56, "briceb", "#5c3f00", "middle")
        + "</g>"
    )
    body.append(T(ccx, ccy + 108, "RANK", 12, "fmono", MUT, "middle", spacing="3"))
    anim += (
        "@keyframes coinFlip{0%,72%,100%{transform:perspective(500px) rotateY(0)}"
        "82%{transform:perspective(500px) rotateY(180deg)}92%{transform:perspective(500px) rotateY(360deg)}}\n"
        ".coinFlip{animation:coinFlip 6s ease-in-out infinite;transform-box:view-box}\n"
    )
    defs_s = "<defs>" + "".join(defs) + "</defs>"
    return make_svg(W, H, "GitHub stats", defs_s, "".join(body), anim)


def card_langs_half(d):
    W, H = 630, 430
    langs = (d.get("languages") or [])[:6]
    if not langs:
        langs = [("Python", 100.0)]
    rest = max(0.0, 100.0 - sum(p for _, p in langs))
    slices = langs + ([("Other", rest)] if rest > 0.5 else [])
    total = sum(p for _, p in slices) or 1.0
    CX, CY, RX_, RY, SW = 265, 225, 128, 46, 44
    # Ramanujan circumference for dasharray units
    C = math.pi * (3 * (RX_ + RY) - math.sqrt((3 * RX_ + RY) * (RX_ + 3 * RY)))
    defs = [
        f'<clipPath id="donutBot"><rect x="0" y="{CY}" width="{W}" height="{H - CY}"/></clipPath>',
    ]
    body = [T(40, 56, "Most Used Languages", 26, "briceb", TXT),
            T(40, 80, "by bytes across public repos", 12, "fmono", MUT)]
    anim = "@keyframes drop{from{transform:translateY(30px);opacity:0}to{transform:translateY(0);opacity:1}}\n.drop{animation:drop .7s cubic-bezier(.2,.8,.3,1) both}\n"
    anim += "@keyframes lift{0%,100%{transform:translateY(0)}50%{transform:translateY(-8px)}}\n.lift{animation:lift 3.2s ease-in-out infinite}\n"

    acc = 0.0
    slice_elems = []
    for i, (name, pct) in enumerate(slices):
        frac = pct / total
        dash = frac * C
        offset = -acc / total * C
        acc += pct
        col = lang_color(name) if name != "Other" else "#3A3D44"
        dark = shade(col, 0.55)
        # extruded wall (bottom half only)
        wall = (
            f'<ellipse cx="{CX}" cy="{CY + 9}" rx="{RX_}" ry="{RY}" fill="none" '
            f'stroke="{dark}" stroke-width="{SW}" stroke-dasharray="{dash:.1f} {C - dash:.1f}" '
            f'stroke-dashoffset="{offset:.1f}"/>'
        )
        main = (
            f'<ellipse cx="{CX}" cy="{CY}" rx="{RX_}" ry="{RY}" fill="none" '
            f'stroke="{col}" stroke-width="{SW}" stroke-dasharray="{dash:.1f} {C - dash:.1f}" '
            f'stroke-dashoffset="{offset:.1f}"/>'
        )
        gcls = "drop lift" if i == 0 else "drop"
        delay = i * 0.12
        slice_elems.append(
            f'<g class="{gcls}" style="animation-delay:{delay:.2f}s">'
            f'<g clip-path="url(#donutBot)">{wall}</g>{main}</g>'
        )
    body.append("".join(slice_elems))
    # inner hole disc to fake donut depth
    body.append(
        f'<ellipse cx="{CX}" cy="{CY}" rx="{RX_ - SW / 2 - 2}" ry="{RY - SW / 2 - 2}" '
        f'fill="{CARD}" opacity=".92"/>'
    )
    body.append(T(CX, CY - 4, f"{slices[0][1]:.0f}%", 26, "briceb", TXT, "middle"))
    body.append(T(CX, CY + 16, slices[0][0], 12, "fmono", MUT, "middle"))

    # legend
    lx = 445
    ly = 130
    for i, (name, pct) in enumerate(slices):
        col = lang_color(name) if name != "Other" else "#3A3D44"
        body.append(f'<circle cx="{lx + 8}" cy="{ly - 4}" r="7" fill="{col}"/>')
        body.append(T(lx + 24, ly, name, 15, "bric", TXT))
        body.append(T(600, ly, f"{pct:.1f}%", 13, "fmono", MUT, "end"))
        ly += 40
    defs_s = "<defs>" + "".join(defs) + "</defs>"
    return make_svg(W, H, "Most used languages", defs_s, "".join(body), anim)


def streak_runs(days):
    """Return (current_streak, longest_streak, current_start, longest_range)."""
    counts = {d["date"]: d["count"] for d in days}
    today = date.today()
    def has(dt):
        return counts.get(dt.isoformat(), 0) > 0
    cur = 0
    dcur = today
    if not has(dcur):
        dcur -= timedelta(days=1)
    while has(dcur):
        cur += 1
        dcur -= timedelta(days=1)
    cur_start = dcur + timedelta(days=1)
    # longest
    best = cur_len = 0
    best_start = best_end = None
    run_start = None
    prev = None
    all_dates = sorted(counts)
    for ds in all_dates:
        dt = datetime.strptime(ds, "%Y-%m-%d").date()
        if counts[ds] > 0:
            if prev is None or (dt - prev).days > 1:
                run_start = dt
                cur_len = 1
            else:
                cur_len += 1
            if cur_len > best:
                best, best_start, best_end = cur_len, run_start, dt
            prev = dt
        else:
            prev = None
    return cur, best, cur_start, (best_start, best_end)


def card_streak(d):
    W, H = 1280, 320
    days = d.get("calendar") or []
    if not days:
        # sample fallback grid
        days = [{"date": (date.today() - timedelta(days=i)).isoformat(),
                 "count": (i * 7) % 9} for i in range(370, -1, -1)]
    cur, best, cur_start, (bs, be) = streak_runs(days)
    today = date.today()
    defs = [
        '<linearGradient id="flameG" x1="0" y1="0" x2="0" y2="1">'
        '<stop offset="0" stop-color="#FFD45C"/><stop offset="1" stop-color="#FF8A3D"/></linearGradient>',
        '<linearGradient id="ringG" x1="0" y1="0" x2="1" y2="1">'
        '<stop offset="0" stop-color="#8FD694"/><stop offset="1" stop-color="#FFD45C"/></linearGradient>',
    ]
    body = [T(48, 54, "Contribution Streak", 28, "briceb", TXT),
            T(48, 80, "consecutive days with at least one contribution", 13, "fmono", MUT)]
    panels = [
        ("Total / year", f'{d.get("yearContrib", 0):,}',
         f'{(today - timedelta(days=365)).strftime("%b %d, %Y")} — {today.strftime("%b %d, %Y")}'),
        ("Current streak", f"{cur}", f"since {cur_start.strftime('%b %d, %Y')}"),
        ("Longest streak", f"{best}",
         f"{bs.strftime('%b %d')} — {be.strftime('%b %d, %Y')}" if bs else "—"),
    ]
    px = [90, 480, 870]
    for i, (label, val, sub) in enumerate(panels):
        x = px[i]
        body.append(
            f'<rect x="{x}" y="104" width="330" height="150" rx="16" fill="#14161A" stroke="{BORDER}"/>'
        )
        body.append(T(x + 26, 142, label, 13, "fmono", MUT))
        if i == 1:
            # flame + progress ring
            body.append(
                f'<circle cx="{x + 285}" cy="180" r="34" fill="none" stroke="#23262B" stroke-width="7"/>'
                f'<circle cx="{x + 285}" cy="180" r="34" fill="none" stroke="url(#ringG)" stroke-width="7" '
                f'stroke-linecap="round" stroke-dasharray="{2 * math.pi * 34 * min(cur / max(best, 1), 1):.1f} 999" '
                f'transform="rotate(-90 {x + 285} 180)" class="ringDraw"/>'
            )
            body.append(
                f'<g class="flame" transform="translate({x + 268},138) scale(1.5)">'
                f'<path d="M12 2.5c.9 3.4-1.4 4.6-2.2 6.6-1.3 3.1.4 6.4 3.2 7.7 2.9 1.3 6.3.4 7.6-2.2.9-1.8.4-3.9-.9-5.3-.3 1.2-1 2.1-2 2.6.7-3.4-.2-7.4-2.7-10.2-.9 1.3-2 1.9-3 1.4z" fill="url(#flameG)"/></g>'
            )
            body.append(T(x + 285, 240, f"{min(cur / max(best, 1) * 100, 100):.0f}% of best", 11, "fmono", MUT, "middle"))
        else:
            body.append(T(x + 26, 216, val, 46, "briceb", TXT))
        body.append(T(x + 26, 244 if i != 1 else 262, sub, 12, "fmono", MUT))
    anim = (
        "@keyframes flameF{0%,100%{transform:scaleY(1) skewX(0)}30%{transform:scaleY(1.12) skewX(-4deg)}"
        "60%{transform:scaleY(.92) skewX(4deg)}}\n"
        ".flame{animation:flameF 1.4s ease-in-out infinite;transform-box:fill-box;transform-origin:bottom center}\n"
        "@keyframes ringP{0%,100%{stroke-width:7}50%{stroke-width:8.5}}\n"
        ".ringDraw{animation:ringP 2.4s ease-in-out infinite}\n"
    )
    defs_s = "<defs>" + "".join(defs) + "</defs>"
    return make_svg(W, H, "Contribution streak", defs_s, "".join(body), anim)


def card_tetris(d):
    W, H = 1280, 250
    days = d.get("calendar") or []
    if not days:
        days = [{"date": (date.today() - timedelta(days=i)).isoformat(),
                 "count": (i * 13) % 11} for i in range(370, -1, -1)]
    # organise into weeks x days like the GitHub calendar
    bydate = {x["date"]: x["count"] for x in days}
    start = datetime.strptime(days[0]["date"], "%Y-%m-%d").date()
    grid = []
    for w in range(53):
        col = []
        for r in range(7):
            dt = start + timedelta(days=w * 7 + r)
            col.append((dt, bydate.get(dt.isoformat(), 0)))
        grid.append(col)
    GX, GY, CELL, PITCH = 64, 58, 15, 18
    GW, GH = 53 * PITCH, 7 * PITCH
    defs = [
        '<linearGradient id="sweepG" x1="0" y1="0" x2="1" y2="0">'
        '<stop offset="0" stop-color="#fff" stop-opacity="0"/>'
        '<stop offset=".5" stop-color="#fff" stop-opacity=".16"/>'
        '<stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient>',
        '<clipPath id="gridClip"><rect x="%d" y="%d" width="%d" height="%d"/></clipPath>'
        % (GX - 4, GY - 4, GW + 8, GH + 8),
    ]
    body = []
    # crane rail + crane
    body.append(
        f'<line x1="{GX - 20}" y1="30" x2="{GX + GW + 20}" y2="30" stroke="#33363D" stroke-width="3"/>'
        f'<line x1="{GX - 20}" y1="30" x2="{GX + GW + 20}" y2="30" stroke="{BUTTER}" stroke-width="1" stroke-dasharray="6 8" opacity=".5"/>'
    )
    body.append(
        f'<g class="crane">'
        f'<rect x="-24" y="18" width="48" height="16" rx="4" fill="{BUTTER}"/>'
        f'<rect x="-24" y="18" width="48" height="6" rx="3" fill="#FFF3C4"/>'
        f'<circle cx="-14" cy="35" r="4" fill="#191410"/><circle cx="14" cy="35" r="4" fill="#191410"/>'
        f'<line x1="0" y1="34" x2="0" y2="46" stroke="#A29CA4" stroke-width="2"/>'
        f'<g class="claw"><path d="M-8 46 l8 10 8-10" fill="none" stroke="{TANGERINE}" stroke-width="3" stroke-linecap="round"/>'
        f'<rect x="-8" y="56" width="16" height="15" rx="2" fill="{SAGE}"/></g>'
        f"</g>"
    )
    # grid cells
    busiest = max(((c, dt) for w, col in enumerate(grid) for r, (dt, c) in enumerate(col)),
                  key=lambda t: t[0], default=(0, None))
    today_s = date.today().isoformat()
    cell_cls = ""
    for w in range(53):
        for r in range(7):
            dt, cnt = grid[w][r]
            x, y = GX + w * PITCH, GY + r * PITCH
            col = heat_color(cnt)
            cls = f"cell col{w}"
            if dt.isoformat() == today_s:
                cls += " today"
            extra = ""
            if busiest[1] and dt == busiest[1]:
                extra = f' data-tip="1"'
            stroke_attr = f' stroke="{TANGERINE}" stroke-width="1.5"' if "today" in cls else ""
            body.append(
                f'<rect x="{x}" y="{y}" width="{CELL}" height="{CELL}" rx="2.5" '
                f'fill="{col}" class="{cls}"{stroke_attr} {extra}/>'
            )
    # month labels
    for w in range(53):
        dt = grid[w][0][0]
        if dt.day <= 7:
            body.append(T(GX + w * PITCH + 8, GY - 8, dt.strftime("%b"), 10, "fmono", MUT, "middle"))
    for r, lab in [(0, "Sun"), (2, "Tue"), (4, "Thu"), (6, "Sat")]:
        body.append(T(GX - 10, GY + r * PITCH + 11, lab, 10, "fmono", MUT, "end"))
    # light sweep clipped to grid
    body.append(
        f'<g clip-path="url(#gridClip)"><rect x="{GX - 140}" y="{GY - 6}" width="120" height="{GH + 12}" '
        f'fill="url(#sweepG)" class="sweep"/></g>'
    )
    # busiest tooltip
    if busiest[1]:
        # find position
        pos = None
        for w in range(53):
            for r in range(7):
                if grid[w][r][0] == busiest[1]:
                    pos = (w, r)
        if pos:
            tx = GX + pos[0] * PITCH + CELL / 2
            ty = GY + pos[1] * PITCH - 12
            label = f'{busiest[0]} · {busiest[1].strftime("%b %d")}'
            body.append(
                f'<g class="tip"><rect x="{tx - 62}" y="{ty - 26}" width="124" height="24" rx="6" '
                f'fill="#1B1D21" stroke="{BUTTER}" stroke-width="1"/>'
                + T(tx, ty - 9, label, 11, "fmono", BUTTER, "middle") + "</g>"
            )
    # legend
    lx = GX + GW - 5 * 22 - 40
    ly = GY + GH + 30
    body.append(T(lx - 46, ly + 9, "Less", 10, "fmono", MUT))
    for i, c in enumerate(HEAT):
        body.append(f'<rect x="{lx + i * 22}" y="{ly}" width="15" height="15" rx="3" fill="{c}" stroke="#26292E"/>')
    body.append(T(lx + 5 * 22 + 8, ly + 12, "More", 10, "fmono", MUT))
    body.append(T(W - 40, 34, "Contribution Tetris", 17, "bricb", TXT, "end"))
    body.append(T(W - 40, 52, "every day drops in · the year clears on loop", 11, "fmono", MUT, "end"))

    anim = "@keyframes tdot{0%,100%{transform:translateY(0)}50%{transform:translateY(-4px)}}\n"
    # per-column drop/clear keyframes (16s loop)
    for c in range(53):
        s = 4 + c * 0.95
        land = s + 3.2
        anim += (
            f"@keyframes col{c}{{0%,{s:.2f}%{{transform:translateY(-190px);opacity:0}}"
            f"{s + 2.2:.2f}%{{transform:translateY(-16px);opacity:1}}"
            f"{land:.2f}%{{transform:translateY(3px)}}"
            f"{land + 1.2:.2f}%,78%{{transform:translateY(0);opacity:1}}"
            f"86%{{transform:translateY(0) scale(1.55);opacity:.9}}"
            f"93%{{transform:translateY(0) scale(2.1);opacity:0}}"
            f"100%{{transform:translateY(-190px) scale(1);opacity:0}}}}\n"
            f".col{c}{{animation:col{c} 16s cubic-bezier(.3,.7,.4,1) infinite}}\n"
        )
    anim += (
        f"@keyframes craneMove{{0%{{transform:translateX(0)}}52%{{transform:translateX({GW - 60}px)}}"
        f"60%{{transform:translateX({GW - 60}px)}}68%{{transform:translateX(0)}}100%{{transform:translateX(0)}}}}\n"
        ".crane{animation:craneMove 16s ease-in-out infinite}\n"
        "@keyframes clawUp{0%,66%{transform:translateY(0)}74%{transform:translateY(-46px)}"
        "80%,100%{transform:translateY(0)}}\n"
        ".claw{animation:clawUp 16s ease-in-out infinite}\n"
        f"@keyframes sweepX{{0%{{transform:translateX(-160px);opacity:0}}8%,88%{{opacity:1}}"
        f"92%,100%{{transform:translateX({GW + 320}px);opacity:0}}}}\n"
        ".sweep{animation:sweepX 16s linear infinite}\n"
        "@keyframes tipP{0%,100%{opacity:0}12%,70%{opacity:1}82%,100%{opacity:0}}\n"
        ".tip{animation:tipP 16s ease-in-out infinite}\n"
        "@keyframes todayP{0%,100%{stroke:#FF8A3D;stroke-width:2;opacity:1}50%{stroke:#FF8A3D;stroke-width:3;opacity:.6}}\n"
        ".today{animation:todayP 2s ease-in-out infinite}\n"
    )
    defs_s = "<defs>" + "".join(defs) + "</defs>"
    return make_svg(W, H, "Contribution Tetris", defs_s, "".join(body), anim)


def card_ribbon(d):
    W, H = 1280, 400
    days = (d.get("calendar") or [])[-60:]
    if not days:
        days = [{"date": (date.today() - timedelta(days=59 - i)).isoformat(),
                 "count": (i * 11) % 14} for i in range(60)]
    FLOOR = 336
    x0, x1 = 90, 1190
    n = len(days)
    step = (x1 - x0) / max(n - 1, 1)
    counts = [x["count"] for x in days]
    mx = max(counts) or 1
    pts = []
    for i, c in enumerate(counts):
        x = x0 + i * step
        h = 14 + (math.log1p(c) / math.log1p(mx)) * 165
        pts.append((x, FLOOR - h, c))
    # ridge path for the dot
    ridge = "M " + " L ".join(f"{x:.1f} {y:.1f}" for x, y, _ in pts)
    defs = [
        '<linearGradient id="faceG" x1="0" y1="0" x2="0" y2="1">'
        '<stop offset="0" stop-color="#FFB066"/><stop offset="1" stop-color="#C75E1F"/></linearGradient>',
        '<linearGradient id="dotG" x1="0" y1="0" x2="0" y2="1">'
        '<stop offset="0" stop-color="#FFD45C"/><stop offset="1" stop-color="#FF8A3D"/></linearGradient>',
    ]
    body = [T(48, 52, "Contribution Activity", 26, "briceb", TXT),
            T(48, 78, "last 60 days · extruded ridge", 13, "fmono", MUT)]
    # floor grid
    for gy in range(FLOOR, H, 16):
        body.append(f'<line x1="60" y1="{gy}" x2="{W - 40}" y2="{gy}" stroke="#1B1D21" stroke-width="1"/>')
    for k in range(-6, 8):
        body.append(f'<line x1="{60 + k * 90}" y1="{FLOOR}" x2="{60 + k * 90 + 130}" y2="{H}" stroke="#1B1D21" stroke-width="1"/>')
    body.append(f'<line x1="60" y1="{FLOOR}" x2="{W - 40}" y2="{FLOOR}" stroke="#2A2D33" stroke-width="1.5"/>')

    anim = "@keyframes rise{from{transform:translateY(60px);opacity:0}to{transform:translateY(0);opacity:1}}\n.rise{animation:rise 1s cubic-bezier(.2,.8,.3,1) both}\n"
    ribbon = ['<g class="rise">']
    DX, DY = -11, -15
    for i in range(n - 1):
        x_a, y_a, c_a = pts[i]
        x_b, y_b, c_b = pts[i + 1]
        hn = ((c_a + c_b) / 2) / mx
        roof_col = shade(TANGERINE, 0.35 + 0.65 * (1 - hn)) if hn < 0.75 else BUTTER
        roof_col = mix_hex(BUTTER, TANGERINE, clamp(hn * 1.15))
        roof_col = shade(roof_col, 1.28)
        # roof quad (top surface, extruded up-back)
        ribbon.append(
            f'<polygon points="{x_a},{y_a} {x_b},{y_b} {x_b + DX},{y_b + DY} {x_a + DX},{y_a + DY}" '
            f'fill="{roof_col}"/>'
        )
        # front face
        ribbon.append(
            f'<polygon points="{x_a},{y_a} {x_b},{y_b} {x_b},{FLOOR} {x_a},{FLOOR}" fill="url(#faceG)" opacity=".92"/>'
        )
    # end caps
    ribbon.append(f'<polygon points="{pts[0][0]},{pts[0][1]} {pts[0][0] + DX},{pts[0][1] + DY} {pts[0][0] + DX},{FLOOR + DY} {pts[0][0]},{FLOOR}" fill="{shade(TANGERINE, .8)}"/>')
    ribbon.append(f'<polygon points="{pts[-1][0]},{pts[-1][1]} {pts[-1][0] + DX},{pts[-1][1] + DY} {pts[-1][0] + DX},{FLOOR + DY} {pts[-1][0]},{FLOOR}" fill="{shade(TANGERINE, .8)}"/>')
    # ridge highlight line
    ribbon.append(f'<path d="{ridge}" fill="none" stroke="#FFE3C2" stroke-width="2" stroke-opacity=".8"/>')
    ribbon.append("</g>")
    body.append("".join(ribbon))

    # dot riding the ridge
    ridge_css = ridge.replace("'", "")
    body.append(
        f'<circle r="13" fill="url(#dotG)" opacity=".25" class="dotGlow" '
        f'style="offset-path:path(\'{ridge_css}\');offset-distance:55%;offset-rotate:0deg;offset-anchor:center;transform-box:fill-box"/>'
        f'<circle r="6" fill="{BUTTER}" stroke="#191410" stroke-width="1.5" class="dotRide" '
        f'style="offset-path:path(\'{ridge_css}\');offset-distance:55%;offset-rotate:0deg;offset-anchor:center;transform-box:fill-box"/>'
    )
    anim += (
        "@keyframes ride{from{offset-distance:0%}to{offset-distance:100%}}\n"
        ".dotRide,.dotGlow{animation:ride 9s linear infinite}\n"
        "@keyframes glowP{0%,100%{opacity:.15}50%{opacity:.4}}\n"
        ".dotGlow{animation:ride 9s linear infinite,glowP 2s ease-in-out infinite}\n"
    )
    # peak tag
    pk = max(pts, key=lambda p: p[1])
    pk_i = pts.index(pk)
    pdate = days[pk_i]["date"]
    try:
        pdate = datetime.strptime(pdate, "%Y-%m-%d").strftime("%b %d")
    except Exception:
        pass
    body.append(
        f'<g class="peak"><rect x="{pk[0] - 52}" y="{pk[1] - 40}" width="104" height="24" rx="7" '
        f'fill="#1B1D21" stroke="{BUTTER}" stroke-width="1"/>'
        + T(pk[0], pk[1] - 23, f"peak {pk[2]} · {pdate}", 11, "fmono", BUTTER, "middle") + "</g>"
    )
    anim += "@keyframes peakP{0%,100%{opacity:.55}50%{opacity:1}}\n.peak{animation:peakP 2.6s ease-in-out infinite}\n"
    defs_s = "<defs>" + "".join(defs) + "</defs>"
    return make_svg(W, H, "Contribution activity ribbon", defs_s, "".join(body), anim)


def mix_hex(c1, c2, t):
    def rgb(c):
        h = c.lstrip("#")
        return [int(h[i:i + 2], 16) for i in (0, 2, 4)]
    a, b = rgb(c1), rgb(c2)
    return "#%02X%02X%02X" % tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


MEDALS = ["#CD7F32", "#C7C9CE", "#FFD45C"]  # bronze silver gold
METAL_NAME = {0: "BRONZE", 1: "SILVER", 2: "GOLD"}


def medal_for(value, tiers):
    """tiers: list of (threshold, medal_index). returns (medal_idx, pct_to_next, cur_label)."""
    idx = -1
    for i, (thr, _) in enumerate(tiers):
        if value >= thr:
            idx = i
    if idx == len(tiers) - 1:
        return idx, 100.0, f"{value:,}"
    lo = tiers[idx][0] if idx >= 0 else 0
    hi = tiers[idx + 1][0]
    pct = clamp((value - lo) / max(hi - lo, 1)) * 100
    return idx + 1 if idx >= 0 else 0, pct, f"{value:,}"


def card_trophies(d):
    W, H = 1280, 420
    metrics = [
        ("Commits", d.get("commits", 0), [(10, 0), (60, 1), (200, 2)]),
        ("Stars", d.get("stars", 0), [(5, 0), (25, 1), (80, 2)]),
        ("PRs", d.get("prs", 0), [(5, 0), (25, 1), (80, 2)]),
        ("Repos", d.get("repos", 0), [(3, 0), (10, 1), (25, 2)]),
        ("Followers", d.get("followers", 0), [(10, 0), (50, 1), (150, 2)]),
        ("Issues", d.get("issues", 0), [(5, 0), (25, 1), (80, 2)]),
        ("Years", int(d.get("ageYears", 1)), [(1, 0), (2, 1), (4, 2)]),
    ]
    defs = []
    for mi, mc in enumerate(MEDALS):
        lite = shade(mc, 1.35)
        dark = shade(mc, 0.6)
        defs.append(
            f'<linearGradient id="metal{mi}" x1="0" y1="0" x2="1" y2="0">'
            f'<stop offset="0" stop-color="{dark}"/><stop offset=".28" stop-color="{lite}"/>'
            f'<stop offset=".55" stop-color="{mc}"/><stop offset=".8" stop-color="{lite}"/>'
            f'<stop offset="1" stop-color="{dark}"/></linearGradient>'
        )
        defs.append(
            f'<linearGradient id="spot{mi}" x1="0" y1="0" x2="0" y2="1">'
            f'<stop offset="0" stop-color="#FFF6E0" stop-opacity=".28"/>'
            f'<stop offset="1" stop-color="#FFF6E0" stop-opacity="0"/></linearGradient>'
        )
    defs.append(
        '<clipPath id="cupClip"><path d="M-26 8 C-26 -12 -14 -26 0 -26 C14 -26 26 -12 26 8 L26 12 L-26 12 Z"/>'
        '<rect x="-5" y="12" width="10" height="16"/><path d="M-24 30 L24 30 L18 40 L-18 40 Z"/></clipPath>'
    )
    body = [T(48, 50, "Trophy Cabinet", 28, "briceb", TXT),
            T(48, 76, "auto-ranked by real GitHub activity", 13, "fmono", MUT)]
    anim = (
        "@keyframes floaty{0%,100%{transform:translateY(0)}50%{transform:translateY(-9px)}}\n"
        "@keyframes spotP{0%,100%{opacity:.5}50%{opacity:.9}}\n"
        "@keyframes spec{0%{transform:translateX(-46px)}55%,100%{transform:translateX(46px)}}\n"
        ".floaty{animation:floaty 4.2s ease-in-out infinite}\n"
        ".spotP{animation:spotP 3.4s ease-in-out infinite}\n"
        ".spec{animation:spec 3.6s ease-in-out infinite alternate}\n"
    )
    n = len(metrics)
    spacing = (W - 160) / (n - 1)
    for i, (label, value, tiers) in enumerate(metrics):
        midx, pct, cur = medal_for(value, tiers)
        cx = 80 + i * spacing
        mc = MEDALS[midx]
        cup_y = 205
        body.append(
            f'<g class="spotP"><polygon points="{cx - 60},{cup_y - 120} {cx + 60},{cup_y - 120} '
            f'{cx + 95},{cup_y + 60} {cx - 95},{cup_y + 60}" fill="url(#spot{midx})"/></g>'
        )
        body.append(f'<ellipse cx="{cx}" cy="{cup_y + 62}" rx="58" ry="10" fill="#000" opacity=".35"/>')
        # pedestal
        body.append(
            f'<polygon points="{cx - 46},{cup_y + 44} {cx + 46},{cup_y + 44} {cx + 58},{cup_y + 32} {cx - 34},{cup_y + 32}" fill="#26292E"/>'
            f'<rect x="{cx - 46}" y="{cup_y + 44}" width="92" height="52" rx="4" fill="#1B1D21" stroke="#2E3138"/>'
            f'<polygon points="{cx + 46},{cup_y + 44} {cx + 58},{cup_y + 32} {cx + 58},{cup_y + 84} {cx + 46},{cup_y + 96}" fill="#14161A"/>'
        )
        body.append(T(cx, cup_y + 76, METAL_NAME[midx], 10, "fmono", mc, "middle", spacing="1"))
        # trophy (floating)
        body.append(
            f'<g class="floaty tb" style="animation-delay:{-i * 0.55:.2f}s">'
            f'<g transform="translate({cx},{cup_y})">'
            f'<ellipse cx="0" cy="-6" rx="30" ry="24" fill="{mc}" opacity=".18"/>'
            f'<g clip-path="url(#cupClip)">'
            f'<path d="M-30 -30 C-30 8 -16 22 0 22 C16 22 30 8 30 -30 Z" fill="url(#metal{midx})"/>'
            f'<rect x="-5" y="12" width="10" height="16" fill="url(#metal{midx})"/>'
            f'<path d="M-24 30 L24 30 L18 40 L-18 40 Z" fill="url(#metal{midx})"/>'
            f'<ellipse class="spec tb" cx="0" cy="0" rx="9" ry="26" fill="#fff" opacity=".4"/>'
            f"</g>"
            f'<path d="M-26 8 C-34 8 -36 2 -34 -4 M26 8 C34 8 36 2 34 -4" fill="none" stroke="{mc}" stroke-width="4" stroke-linecap="round"/>'
            f"</g></g>"
        )
        # progress bar
        by = cup_y + 118
        body.append(f'<rect x="{cx - 52}" y="{by}" width="104" height="7" rx="3.5" fill="#1B1D21" stroke="#23262B"/>')
        body.append(
            f'<rect x="{cx - 52}" y="{by}" width="{104 * pct / 100:.1f}" height="7" rx="3.5" fill="{mc}"/>'
        )
        body.append(T(cx, by + 24, label, 11, "fmono", MUT, "middle"))
        body.append(T(cx, by + 40, cur, 12, "bricb", TXT, "middle"))
    defs_s = "<defs>" + "".join(defs) + "</defs>"
    return make_svg(W, H, "Trophy cabinet", defs_s, "".join(body), anim)


def card_achievements(ach, sample=False):
    W = 1280
    shown = ach[:12]
    cols = 6
    rows = math.ceil(len(shown) / cols)
    H = 120 + rows * 128 + 30
    body = [T(48, 54, "GitHub Achievements", 28, "briceb", TXT),
            T(48, 82, f"{len(shown)} of {len(ach)} unlocked", 13, "fmono", MUT)]
    if sample:
        body.append(T(W - 48, 54, "sample data", 12, "fmono", MUT, "end", opacity=0.7))
    anim = ""
    anim += "@keyframes achIn{from{transform:rotateY(90deg) scale(.6);opacity:0}to{transform:rotateY(0) scale(1);opacity:1}}\n"
    anim += "@keyframes achFlip{0%,78%,100%{transform:perspective(400px) rotateY(0)}86%{transform:perspective(400px) rotateY(180deg)}94%{transform:perspective(400px) rotateY(360deg)}}\n"
    anim += ".achIn{animation:achIn .6s cubic-bezier(.2,.8,.3,1) both}\n.achFlip{animation:achFlip 8s ease-in-out infinite}\n"
    R = 46
    gap_x = (W - 96) / cols
    start_y = 120
    for i, (name, tier) in enumerate(shown):
        r, c = divmod(i, cols)
        cx = 48 + gap_x * c + gap_x / 2
        cy = start_y + r * 128 + 52
        tc = TIER_COLORS.get(tier, "#C7C9CE")
        pts = " ".join(
            f"{cx + R * math.cos(math.radians(60 * k)):.1f},{cy + R * math.sin(math.radians(60 * k)):.1f}"
            for k in range(6)
        )
        body.append(
            f'<g class="achFlip" style="animation-delay:{-i * 1.1:.2f}s">'
            f'<g class="achIn tb" style="animation-delay:{i * 0.09:.2f}s">'
            f'<polygon points="{pts}" fill="#14161A" stroke="{tc}" stroke-width="2" opacity=".95"/>'
            f'<polygon points="{pts}" fill="none" stroke="#fff" stroke-width=".5" opacity=".08"/>'
            f'<g transform="translate({cx - 14},{cy - 14}) scale(1.17)" stroke="{tc}" fill="none" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
            f'<path d="{ach_glyph(name)}"/></g>'
            f'<rect x="{cx + 18}" y="{cy - 44}" width="30" height="17" rx="5" fill="{tc}"/>'
            + T(cx + 33, cy - 31, {"bronze": "×1", "silver": "×2", "gold": "×3", "platinum": "×3"}[tier], 10, "fmono", "#191410", "middle")
            + "</g></g>"
        )
        short = name if len(name) <= 16 else name[:15] + "…"
        body.append(T(cx, cy + R + 22, short, 11, "fmono", MUT, "middle"))
        body.append(T(cx, cy + R + 38, tier, 10, "fmono", tc, "middle"))
    return make_svg(W, H, "GitHub achievements", "", "".join(body), anim)


CP_PLATFORMS = [
    ("LeetCode", "LeetCode"), ("CodeChef", "CodeChef"),
    ("GeeksforGeeks", "GeeksforGeeks"), ("HackerRank", "HackerRank"),
]


def card_coding(coding):
    W, H = 1280, 330
    defs = []
    body = [T(48, 48, "Competitive Programming", 26, "briceb", TXT),
            T(48, 74, "live counts · refreshed daily", 13, "fmono", MUT)]
    anim = (
        "@keyframes shine{0%{transform:translateX(-160%) skewX(-18deg)}"
        "55%,100%{transform:translateX(340%) skewX(-18deg)}}\n"
        "@keyframes floater{0%,100%{transform:translateY(0)}50%{transform:translateY(-7px)}}\n"
        ".shine{animation:shine 4.4s ease-in-out infinite}\n"
        ".floater{animation:floater 5.2s ease-in-out infinite}\n"
    )
    pw = 296
    gap = (W - 96 - 4 * pw) / 3
    for i, (key, icon_name) in enumerate(CP_PLATFORMS):
        info = coding.get(key) or SAMPLE_CODING[key]
        solved = int(info.get("solved") or 0)
        rating = info.get("rating")
        bg = SOLIDS[i]
        ink = ink_for(bg)
        x = 48 + i * (pw + gap)
        y = 100
        pct = min(96, max(6, round(solved / 200 * 100))) if solved else 6
        body.append(
            f'<g class="floater tb" style="animation-delay:{-i * 0.9:.2f}s">'
            f'<rect x="{x}" y="{y}" width="{pw}" height="196" rx="16" fill="{bg}"/>'
            f'<rect x="{x}" y="{y}" width="{pw}" height="196" rx="16" fill="none" stroke="{shade(bg, .85)}" stroke-width="1.5"/>'
        )
        # watermark logo
        body.append(
            f'<g opacity=".1" transform="translate({x + pw - 108},{y + 108}) scale(4.2)">'
            f'{icon_centered(icon_name, -12, -12, 24, ink)}</g>'
        )
        # shine sweep
        body.append(
            f'<rect class="shine tb" x="{x}" y="{y}" width="60" height="196" fill="#fff" opacity=".22"/>'
        )
        # platform icon chip + name
        body.append(
            f'<rect x="{x + 20}" y="{y + 20}" width="40" height="40" rx="11" fill="{ink}" opacity=".9"/>'
        )
        body.append(icon_centered(icon_name, x + 40, y + 40, 24, bg))
        body.append(T(x + 72, y + 47, key, 20, "briceb", ink))
        # solved count
        body.append(T(x + 22, y + 116, f"{solved:,}", 52, "briceb", ink))
        body.append(T(x + 24, y + 140, "Solved", 13, "fmono", ink, opacity=0.75))
        status = f"Active" if solved == 0 else (f"Rating {rating}" if rating else "Active")
        body.append(T(x + pw - 22, y + 140, status, 12, "fmono", ink, "end", opacity=0.8))
        if solved == 0:
            body.append(T(x + 22, y + 162, "0 Solved · Active — starter track", 11, "fmono", ink, opacity=0.7))
        # progress
        body.append(
            f'<rect x="{x + 22}" y="{y + 168}" width="{pw - 44}" height="9" rx="4.5" fill="{ink}" opacity=".18"/>'
            f'<rect x="{x + 22}" y="{y + 168}" width="{(pw - 44) * pct / 100:.1f}" height="9" rx="4.5" fill="{ink}"/>'
        )
        body.append("</g>")
    return make_svg(W, H, "Competitive programming", "", "".join(body), anim)


PROJECTS = [
    ("Aura-AI", "https://github.com/kartik-pareek-ai/Aura-AI",
     "Open-source AI career mentorship workspace with resume parsing, anonymous SQLite progress tracking, and streaming Groq LLM inference.",
     "Python", ["Python", "Flask", "React", "SQLite"]),
    ("Hinglish-LLM-Bench", "https://github.com/kartik-pareek-ai/Hinglish-LLM-Bench",
     "Evaluation benchmark testing LLM reasoning, instruction-following, and natural code-mixed Hindi-English understanding.",
     "Python", ["Python", "JSON", "Git"]),
    ("drashyam", "https://github.com/kartik-pareek-ai/drashyam",
     "Native Android media interface pairing a headless Rust core engine with a modern Kotlin and Jetpack Compose UI.",
     "Rust", ["Rust", "Kotlin", "Jetpack Compose", "Android"]),
    ("bhagola", "https://github.com/kartik-pareek-ai/bhagola",
     "Fast, lightweight open-source developer utility built for streamlined CLI workflows and local automation.",
     "Python", ["Python", "JavaScript", "Bash", "Git"]),
]


def wrap_text(text, key, size, maxw, maxlines=2):
    words = text.split()
    lines, cur = [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if measure(t, key, size) <= maxw:
            cur = t
        else:
            if cur:
                lines.append(cur)
            cur = w
            if len(lines) >= maxlines:
                break
    if cur and len(lines) < maxlines:
        lines.append(cur)
    if len(lines) >= maxlines and (cur or words):
        # check truncation needed
        full = " ".join(lines)
        if len(" ".join(words)) > len(full):
            lines[-1] = lines[-1].rstrip()
            while lines[-1] and measure(lines[-1] + "…", key, size) > maxw:
                lines[-1] = lines[-1][:-1]
            lines[-1] += "…"
    return lines[:maxlines]


def card_project(p, idx):
    name, url, desc, lang, tech = p
    W, H = 630, 320
    bg = SOLIDS[idx]
    ink = ink_for(bg)
    chip_ink = ink
    body = [
        f'<rect x="0.75" y="0.75" width="{W - 1.5}" height="{H - 1.5}" rx="18" fill="{bg}"/>',
        f'<rect x="0.75" y="0.75" width="{W - 1.5}" height="{H - 1.5}" rx="18" fill="none" stroke="{shade(bg, .85)}" stroke-width="1.5"/>',
    ]
    body.append(T(30, 52, name, 24, "briceb", ink))
    # Public chip
    pw = measure("Public", "fmono", 11) + 18
    body.append(
        f'<rect x="{W - 30 - pw}" y="34" width="{pw:.0f}" height="24" rx="12" fill="none" stroke="{ink}" stroke-opacity=".55"/>'
        + T(W - 30 - pw / 2, 50, "Public", 11, "fmono", ink, "middle", opacity=0.85)
    )
    body.append(f'<line x1="30" y1="66" x2="{W - 30}" y2="66" stroke="{ink}" stroke-opacity=".25"/>')
    lines = wrap_text(desc, "bric", 14, W - 60, 2)
    for i, ln in enumerate(lines):
        body.append(T(30, 96 + i * 22, ln, 14, "bric", ink, opacity=0.88))
    # bottom row: language pill + tech chips
    lcol = lang_color(lang)
    body.append(f'<circle cx="42" cy="{H - 52}" r="6" fill="{lcol}"/>')
    body.append(T(56, H - 45, lang, 13, "fmono", ink, opacity=0.9))
    cx = 56 + measure(lang, "fmono", 13) + 26
    for t in tech[:4]:
        label = t
        tw = measure(label, "fmono", 10.5) + 20
        if cx + tw > W - 24:
            break
        body.append(
            f'<rect x="{cx}" y="{H - 64}" width="{tw:.0f}" height="24" rx="12" fill="{ink}" opacity=".12"/>'
            f'<rect x="{cx}" y="{H - 64}" width="{tw:.0f}" height="24" rx="12" fill="none" stroke="{ink}" stroke-opacity=".3"/>'
        )
        body.append(T(cx + tw / 2, H - 47, label, 10.5, "fmono", ink, "middle", opacity=0.9))
        cx += tw + 8
    return make_svg(W, H, f"{name} — project", "", "".join(body))


LINK_BUTTONS = [
    ("Email", "mailto:kartikpare0@gmail.com", "Email"),
    ("LinkedIn", "https://www.linkedin.com/in/kartikpareekai", "LinkedIn"),
    ("LeetCode", "https://leetcode.com/u/kartikkparik/", "LeetCode"),
    ("CodeChef", "https://www.codechef.com/users/kartikpareekai", "CodeChef"),
    ("GeeksforGeeks", "https://www.geeksforgeeks.org/profile/kartikpareekai", "GeeksforGeeks"),
    ("HackerRank", "https://www.hackerrank.com/profile/kartikpare0", "HackerRank"),
    ("X", "https://x.com/kartikpareekai", "X"),
]


def card_link_button(item, idx):
    label, url, icon_name = item
    W, H = 240, 92
    accent = [TANGERINE, "#0A66C2", "#FFA116", "#5B4636", "#308732", "#2EC866", "#F3EEF6"][idx]
    body = [
        f'<rect x="1" y="1" width="{W - 2}" height="{H - 2}" rx="16" fill="#15171A" stroke="{BORDER}"/>',
        f'<rect x="1" y="1" width="{W - 2}" height="{H - 2}" rx="16" fill="none" stroke="{accent}" stroke-opacity=".25"/>',
    ]
    body.append(icon_centered(icon_name, W / 2, 36, 30, logo_color(icon_name)))
    body.append(T(W / 2, 68, label, 14, "fmono", TXT, "middle"))
    # glowing underline
    defs = [
        '<linearGradient id="ug" x1="0" y1="0" x2="1" y2="0">'
        f'<stop offset="0" stop-color="{accent}" stop-opacity="0"/>'
        f'<stop offset=".5" stop-color="{accent}"/>'
        f'<stop offset="1" stop-color="{accent}" stop-opacity="0"/></linearGradient>',
        '<filter id="glow" x="-60%" y="-60%" width="220%" height="220%">'
        '<feGaussianBlur stdDeviation="3.2" result="b"/>'
        '<feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>',
    ]
    body.append(
        f'<rect x="{W / 2 - 52}" y="78" width="104" height="4" rx="2" fill="url(#ug)" filter="url(#glow)" class="uglow"/>'
    )
    anim = "@keyframes ug{0%,100%{opacity:.45}50%{opacity:1}}\n.uglow{animation:ug 2.8s ease-in-out infinite}\n"
    defs_s = "<defs>" + "".join(defs) + "</defs>"
    return make_svg(W, H, f"{label} link", defs_s, "".join(body), anim)


def card_footer():
    W, H = 1280, 76
    msg = "Thanks for stopping by — let's build something that scales."
    size = 22
    tw = measure(msg, "fmono", size)
    x0 = (W - tw) / 2
    defs = []
    body = [T(x0, 46, msg, size, "fmono", MUT, extra='class="footTxt"')]
    body.append(
        f'<rect x="{x0 + tw + 12:.1f}" y="24" width="13" height="26" rx="3" fill="{TANGERINE}" class="cursor"/>'
    )
    # typing reveal via clip on a group
    body = [
        f'<g class="footClip"><text x="{x0:.1f}" y="46" font-family="fmono" font-size="{size}" fill="{MUT}">{esc(msg)}</text></g>',
        f'<rect x="{x0 + tw + 12:.1f}" y="24" width="13" height="26" rx="3" fill="{TANGERINE}" class="cursor footCur"/>',
    ]
    anim = (
        "@keyframes typeIn{0%{clip-path:inset(0 100% 0 0)}18%,72%{clip-path:inset(0 0% 0 0)}"
        "80%,100%{clip-path:inset(0 100% 0 0)}}\n"
        ".footClip{animation:typeIn 12s ease-in-out infinite}\n"
        "@keyframes curB{0%,100%{opacity:1}50%{opacity:0}}\n"
        ".footCur{animation:curB 1s steps(1) infinite}\n"
    )
    return make_svg(W, H, "Footer", "", "".join(body), anim)


# ------------------------------------------------------------------- main --
def build_readme(gh, coding, ach, ach_sample):
    L = []
    A = L.append
    A('<div align="center">')
    A("")
    A(f"![profile views](https://komarev.com/ghpvc/?username={USER}&icon=0&color=ff8a3d)")
    A("")
    A('<a href="profile/cards/01-header.svg"><img src="profile/cards/01-header.svg" width="100%" alt="header"></a>')
    A("")
    A('<a href="profile/cards/02-about.svg"><img src="profile/cards/02-about.svg" width="100%" alt="about"></a>')
    A("")
    A('<a href="profile/cards/03-tech.svg"><img src="profile/cards/03-tech.svg" width="100%" alt="tech stack"></a>')
    A("")
    A('<p>')
    A('<a href="profile/cards/04a-stats.svg"><img src="profile/cards/04a-stats.svg" width="49%" alt="github stats"></a>')
    A('<a href="profile/cards/04b-langs.svg"><img src="profile/cards/04b-langs.svg" width="49%" alt="languages"></a>')
    A('</p>')
    A("")
    A('<a href="profile/cards/05-streak.svg"><img src="profile/cards/05-streak.svg" width="100%" alt="streak"></a>')
    A("")
    A('<a href="profile/cards/06-tetris.svg"><img src="profile/cards/06-tetris.svg" width="100%" alt="contribution tetris"></a>')
    A("")
    A('<a href="profile/cards/07-ribbon.svg"><img src="profile/cards/07-ribbon.svg" width="100%" alt="activity ribbon"></a>')
    A("")
    A('<a href="profile/cards/08-trophies.svg"><img src="profile/cards/08-trophies.svg" width="100%" alt="trophy cabinet"></a>')
    A("")
    A('<a href="profile/cards/09-achievements.svg"><img src="profile/cards/09-achievements.svg" width="100%" alt="achievements"></a>')
    A("")
    A('<a href="profile/cards/10-coding.svg"><img src="profile/cards/10-coding.svg" width="100%" alt="competitive programming"></a>')
    A("")
    # projects 2x2
    for row in range(2):
        A('<p>')
        for col in range(2):
            i = row * 2 + col
            name, url, *_ = PROJECTS[i]
            A(f'<a href="{url}"><img src="profile/cards/11-project-{i + 1}.svg" width="49%" alt="{name}"></a>')
        A('</p>')
        A("")
    # link buttons
    A('<p>')
    for i, (label, url, _) in enumerate(LINK_BUTTONS):
        A(f'<a href="{url}"><img src="profile/cards/12-link-{i + 1}.svg" width="13.4%" alt="{label}"></a>')
    A('</p>')
    A("")
    A('<a href="profile/cards/13-footer.svg"><img src="profile/cards/13-footer.svg" width="100%" alt="footer"></a>')
    A("")
    A("</div>")
    A("")
    A("<details>")
    A("<summary>Text version of the cards above</summary>")
    A("")
    A(f"- **Header:** Kartik Pareek — {', '.join(ROLES)}. "
      "Jaipur, Rajasthan, India. B.Tech CSE (AI & ML) · Poornima University (2025–2029). "
      "Learning: Agentic AI Systems · Rust & Native Android · DSA. "
      f"{gh.get('followers', 0):,} followers · {gh.get('stars', 0):,} stars · "
      f"{gh.get('repos', 0)} repos · {gh.get('yearContrib', 0):,} contributions in the last year.")
    A("- **About:** short Q&A — builds ML systems and interfaces; shipping Aura-AI, drashyam and friends; React + Rust/FastAPI; agentic AI and Hinglish LLMs.")
    for title, names in TECH_TOOLS.items():
        A(f"- **Tech Stack · {title}:** {', '.join(names)}.")
    monthly = gh.get("monthly") or [0] * 12
    cur_m = date.today().month - 1
    _mn = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
           "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    mnames = [_mn[(cur_m - (11 - i)) % 12] for i in range(12)]
    mvals = ", ".join(f"{n} {v:,}" for n, v in zip(mnames, monthly))
    langs = gh.get("languages") or []
    lang_txt = ", ".join(f"{n} {p:.0f}%" for n, p in langs[:6]) or "no data"
    A(f"- **Stats:** monthly contributions (last 12 months, oldest to newest): {mvals}. "
      f"Computed rank: {rank_for(gh)}. Most-used languages by bytes: {lang_txt}.")
    days = gh.get("calendar") or []
    if days:
        cur_s, best_s, cur_start, (bs, be) = streak_runs(days)
        streak_txt = (f"Total contributions in the last year: {gh.get('yearContrib', 0):,}. "
                      f"Current streak: {cur_s} days (since {cur_start.strftime('%b %d, %Y')}). "
                      f"Longest streak: {best_s} days"
                      + (f" ({bs.strftime('%b %d, %Y')} – {be.strftime('%b %d, %Y')})." if bs else "."))
    else:
        streak_txt = f"Total contributions in the last year: {gh.get('yearContrib', 0):,}."
    A(f"- **Streak:** {streak_txt}")
    cal_days = sum(1 for d in days if d.get("count", 0) > 0)
    A(f"- **Tetris / Ribbon:** the real {len(days)}-day contribution calendar as an animated grid "
      f"({cal_days} active days) and a 60-day activity ribbon.")
    trophy_metrics = [
        ("Commits", gh.get("commits", 0), [(10, 0), (60, 1), (200, 2)]),
        ("Stars", gh.get("stars", 0), [(5, 0), (25, 1), (80, 2)]),
        ("PRs", gh.get("prs", 0), [(5, 0), (25, 1), (80, 2)]),
        ("Repos", gh.get("repos", 0), [(3, 0), (10, 1), (25, 2)]),
        ("Followers", gh.get("followers", 0), [(10, 0), (50, 1), (150, 2)]),
        ("Issues", gh.get("issues", 0), [(5, 0), (25, 1), (80, 2)]),
        ("Years", int(gh.get("ageYears", 1)), [(1, 0), (2, 1), (4, 2)]),
    ]
    trophy_txt = "; ".join(
        f"{label} {value:,} → {METAL_NAME[medal_for(value, tiers)[0]].title()}"
        for label, value, tiers in trophy_metrics)
    A(f"- **Trophies:** {trophy_txt}.")
    if ach:
        ach_txt = "; ".join(f"{n} ({t})" for n, t in ach)
        A(f"- **Achievements:** {len(ach)} unlocked — {ach_txt}.")
    else:
        A("- **Achievements:** none unlocked yet.")
    if ach_sample:
        A("- _Achievements card currently shows sample data (profile scrape unavailable)._")
    cp_txt = "; ".join(
        f"{name}: {coding.get(name, {}).get('solved', 0)} solved"
        + (f", rating {coding[name]['rating']}" if coding.get(name, {}).get("rating") else "")
        for name, _ in CP_PLATFORMS)
    A(f"- **Competitive Programming:** {cp_txt} (live, refreshed daily; '0 Solved · Active' until counts grow).")
    A("- **Projects:** Aura-AI, Hinglish-LLM-Bench, drashyam, bhagola — linked above.")
    A("- **Links:** email, LinkedIn, LeetCode, CodeChef, GeeksforGeeks, HackerRank, X — linked above.")
    A("")
    A("</details>")
    return "\n".join(L)


def main():
    CARDS_DIR.mkdir(parents=True, exist_ok=True)

    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    gh = None
    if token:
        try:
            gh = github_data(token)
            print("github data: live")
        except Exception as e:
            print("github data failed:", e, file=sys.stderr)
            sys.exit(1)
    if gh is None:
        gh = dict(SAMPLE_GH)
        print("github data: SAMPLE fallback")

    coding = fetch_coding()
    ach, ach_sample = scrape_achievements()
    avatar_b64, tile_colors = fetch_avatar(gh.get("avatarUrl") or "")

    cards = {
        "01-header.svg": card_header(gh, avatar_b64, tile_colors),
        "02-about.svg": card_about(gh, avatar_b64),
        "03-tech.svg": card_tech(),
        "04a-stats.svg": card_stats_half(gh),
        "04b-langs.svg": card_langs_half(gh),
        "05-streak.svg": card_streak(gh),
        "06-tetris.svg": card_tetris(gh),
        "07-ribbon.svg": card_ribbon(gh),
        "08-trophies.svg": card_trophies(gh),
        "09-achievements.svg": card_achievements(ach, ach_sample),
        "10-coding.svg": card_coding(coding),
        "13-footer.svg": card_footer(),
    }
    for i, p in enumerate(PROJECTS):
        cards[f"11-project-{i + 1}.svg"] = card_project(p, i)
    for i, b in enumerate(LINK_BUTTONS):
        cards[f"12-link-{i + 1}.svg"] = card_link_button(b, i)

    for old in CARDS_DIR.glob("*.svg"):
        old.unlink()
    for name, svg in cards.items():
        (CARDS_DIR / name).write_text(svg, encoding="utf-8")
        print(f"wrote profile/cards/{name} ({len(svg) / 1024:.0f} KB)")

    readme = build_readme(gh, coding, ach, ach_sample)
    (ROOT / "README.md").write_text(readme, encoding="utf-8")
    print("wrote README.md")
    if STATIC:
        print("STATIC=1: animations omitted")


if __name__ == "__main__":
    main()


