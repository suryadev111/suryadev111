#!/usr/bin/env python3
"""Generate an RPG-style "player card" SVG from public GitHub data.

Environment variables:
  GITHUB_USER   GitHub username (falls back to the first CLI argument)
  GITHUB_TOKEN  optional token (raises the API rate limit; set automatically in Actions)
  OUTPUT_PATH   where to write the SVG (default: profile/player-card.svg)

Uses only the Python standard library. If any API call fails the script exits
with an error WITHOUT touching the existing SVG, so the old card stays visible.
"""
import base64
import html
import json
import math
import os
import sys
import time
import urllib.request
from datetime import datetime, timezone

USER = os.environ.get("GITHUB_USER") or (sys.argv[1] if len(sys.argv) > 1 else "")
OUT = os.environ.get("OUTPUT_PATH", "profile/player-card.svg")
TOKEN = os.environ.get("GITHUB_TOKEN", "")
API = "https://api.github.com"

HEADERS = {
    "Accept": "application/vnd.github+json",
    "User-Agent": "player-card-generator",
    "X-GitHub-Api-Version": "2022-11-28",
}
if TOKEN:
    HEADERS["Authorization"] = f"Bearer {TOKEN}"

# XP weights: tweak these to taste.
XP_PER = {"commits": 10, "prs": 25, "repos": 30, "stars": 20, "followers": 10}

TITLES = [
    (1, "Rookie Coder"),
    (3, "Apprentice Dev"),
    (5, "Code Knight"),
    (8, "Stack Wizard"),
    (12, "Bug Slayer"),
    (17, "System Architect"),
    (25, "Living Legend"),
]

LANG_COLORS = {
    "Java": "#e8963a",
    "Python": "#4b8bbe",
    "JavaScript": "#f1e05a",
    "TypeScript": "#3178c6",
    "HTML": "#e34c26",
    "CSS": "#8a6cff",
    "C": "#aaaaaa",
    "C++": "#f34b7d",
    "Jupyter Notebook": "#DA5B0B",
    "Shell": "#89e051",
    "Dockerfile": "#384d54",
}


def api(path):
    req = urllib.request.Request(API + path, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def esc(text):
    return html.escape(str(text), quote=True)


def fetch_avatar(url):
    """Return a data URI for the avatar, or None if it can't be fetched."""
    try:
        sep = "&" if "?" in url else "?"
        req = urllib.request.Request(f"{url}{sep}s=120", headers={"User-Agent": HEADERS["User-Agent"]})
        with urllib.request.urlopen(req, timeout=20) as resp:
            ctype = resp.headers.get("Content-Type", "image/jpeg").split(";")[0]
            data = base64.b64encode(resp.read()).decode()
        return f"data:{ctype};base64,{data}"
    except Exception as exc:  # avatar is optional
        print(f"avatar skipped: {exc}", file=sys.stderr)
        return None


def collect():
    if not USER:
        raise SystemExit("GITHUB_USER is not set")

    profile = api(f"/users/{USER}")

    repos = []
    for page in range(1, 4):
        batch = api(f"/users/{USER}/repos?per_page=100&type=owner&page={page}")
        repos += batch
        if len(batch) < 100:
            break
    own = [r for r in repos if not r["fork"]]

    stars = sum(r["stargazers_count"] for r in own)

    langs = {}
    for r in own[:40]:
        for lang, size in api(f"/repos/{USER}/{r['name']}/languages").items():
            langs[lang] = langs.get(lang, 0) + size

    commits = api(f"/search/commits?q=author:{USER}&per_page=1")["total_count"]
    time.sleep(2)  # be gentle with the search rate limit
    prs = api(f"/search/issues?q=author:{USER}+type:pr&per_page=1")["total_count"]

    return {
        "name": profile.get("name") or USER,
        "since": (profile.get("created_at") or "")[:4],
        "followers": profile.get("followers", 0),
        "avatar_url": profile.get("avatar_url"),
        "repos": len(own),
        "stars": stars,
        "commits": commits,
        "prs": prs,
        "langs": langs,
    }


def level_info(xp):
    level = int(math.sqrt(xp / 100)) + 1
    base = 100 * (level - 1) ** 2
    nxt = 100 * level ** 2
    return level, base, nxt, (xp - base) / (nxt - base)


def title_for(level):
    title = TITLES[0][1]
    for lv, name in TITLES:
        if level >= lv:
            title = name
    return title


def render(d):
    xp = (
        d["commits"] * XP_PER["commits"]
        + d["prs"] * XP_PER["prs"]
        + d["repos"] * XP_PER["repos"]
        + d["stars"] * XP_PER["stars"]
        + d["followers"] * XP_PER["followers"]
    )
    level, base, nxt, prog = level_info(xp)
    prog = max(0.0, min(1.0, prog))
    title = title_for(level)

    name = esc(d["name"].upper()[:18])
    handle = esc("@" + USER)
    updated = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    avatar = fetch_avatar(d["avatar_url"]) if d.get("avatar_url") else None

    W, H = 800, 270
    bar_x, bar_w = 190, 580

    # --- avatar block ---
    if avatar:
        avatar_svg = (
            '<clipPath id="av"><circle cx="100" cy="100" r="50"/></clipPath>'
            f'<image href="{avatar}" x="50" y="50" width="100" height="100" '
            'clip-path="url(#av)" preserveAspectRatio="xMidYMid slice"/>'
        )
    else:
        avatar_svg = (
            '<circle cx="100" cy="100" r="50" fill="#1a1a33"/>'
            f'<text x="100" y="116" text-anchor="middle" class="initial">{esc(d["name"][:1].upper())}</text>'
        )

    # --- stat chips ---
    chips = [
        ("COMMITS", d["commits"]),
        ("PULL REQUESTS", d["prs"]),
        ("REPOSITORIES", d["repos"]),
        ("STARS", d["stars"]),
        ("FOLLOWERS", d["followers"]),
    ]
    chip_svg = []
    for i, (label, value) in enumerate(chips):
        x = bar_x + i * 118
        chip_svg.append(
            f'<rect class="chip" x="{x}" y="150" width="108" height="46" rx="8"/>'
            f'<text class="chipv" x="{x + 54}" y="173" text-anchor="middle">{value:,}</text>'
            f'<text class="chipl" x="{x + 54}" y="187" text-anchor="middle">{label}</text>'
        )

    # --- language bar ---
    total = sum(d["langs"].values())
    lang_svg = []
    if total:
        top = sorted(d["langs"].items(), key=lambda kv: kv[1], reverse=True)[:5]
        shown_total = sum(v for _, v in top)
        x = float(bar_x)
        segs = []
        legend = []
        lx = bar_x
        for lang, size in top:
            w = bar_w * size / shown_total
            color = LANG_COLORS.get(lang, "#8a6cff")
            segs.append(f'<rect x="{x:.1f}" y="224" width="{w:.1f}" height="10" fill="{color}"/>')
            x += w
            pct = size / total * 100
            label = f"{lang} {pct:.0f}%" if pct >= 1 else f"{lang} <1%"
            legend.append(
                f'<circle cx="{lx + 4}" cy="252" r="4" fill="{color}"/>'
                f'<text class="leg" x="{lx + 13}" y="256">{esc(label)}</text>'
            )
            lx += 22 + int(6.4 * len(label)) + 12
        lang_svg.append('<clipPath id="lb"><rect x="190" y="224" width="580" height="10" rx="5"/></clipPath>')
        lang_svg.append('<g clip-path="url(#lb)">' + "".join(segs) + "</g>")
        lang_svg.extend(legend)
    else:
        lang_svg.append('<text class="leg" x="190" y="256">No language data yet</text>')

    style = """
    .card { fill: #0d0d1a; stroke: #2a2a4a; stroke-width: 1.5; }
    .name { fill: #ffffff; font: 800 30px 'Segoe UI', Arial, sans-serif; }
    .rank { fill: #7df9ff; font: 700 14px 'Segoe UI', Arial, sans-serif; letter-spacing: 2px; }
    .handle { fill: #8b8ba7; font: 600 13px 'Segoe UI', Arial, sans-serif; }
    .lab { fill: #ff2d78; font: 700 11px 'Segoe UI', Arial, sans-serif; letter-spacing: 2px; }
    .xp { fill: #ffffff; font: 600 12px 'Segoe UI', Arial, sans-serif; }
    .lvl { fill: #ffffff; font: 800 16px 'Segoe UI', Arial, sans-serif; }
    .chip { fill: #12122a; stroke: #2a2a4a; stroke-width: 1; }
    .chipv { fill: #7df9ff; font: 800 18px 'Segoe UI', Arial, sans-serif; }
    .chipl { fill: #ff2d78; font: 700 8.5px 'Segoe UI', Arial, sans-serif; letter-spacing: 1px; }
    .leg { fill: #cfd3ff; font: 600 11px 'Segoe UI', Arial, sans-serif; }
    .small { fill: #8b8ba7; font: 600 10px 'Segoe UI', Arial, sans-serif; letter-spacing: 1.5px; }
    .initial { fill: #ff2d78; font: 800 44px 'Segoe UI', Arial, sans-serif; }
    """

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
        f'role="img" aria-label="Player card for {esc(USER)}: level {level}, {esc(title)}">',
        "<defs>"
        '<linearGradient id="g1" x1="0" x2="1" y1="0" y2="0">'
        '<stop offset="0" stop-color="#ff2d78"/><stop offset="1" stop-color="#7df9ff"/></linearGradient>'
        "</defs>",
        f"<style>{style}</style>",
        f'<rect class="card" x="1" y="1" width="{W - 2}" height="{H - 2}" rx="14"/>',
        f'<rect x="16" y="1" width="{W - 32}" height="3" rx="1.5" fill="url(#g1)"/>',
        # left column
        avatar_svg,
        '<circle cx="100" cy="100" r="54" fill="none" stroke="url(#g1)" stroke-width="3"/>',
        '<rect x="58" y="166" width="84" height="28" rx="14" fill="#ff2d78"/>',
        f'<text class="lvl" x="100" y="185" text-anchor="middle">LVL {level}</text>',
        '<text class="small" x="100" y="226" text-anchor="middle">PLAYER ONE</text>',
        f'<text class="small" x="100" y="242" text-anchor="middle">SINCE {esc(d["since"])}</text>',
        # header
        f'<text class="name" x="{bar_x}" y="62">{name}</text>',
        f'<text class="rank" x="{bar_x}" y="86">RANK: {esc(title.upper())}</text>',
        f'<text class="handle" x="{bar_x + bar_w}" y="50" text-anchor="end">{handle}</text>',
        # xp bar
        f'<text class="lab" x="{bar_x}" y="116">EXPERIENCE</text>',
        f'<text class="xp" x="{bar_x + bar_w}" y="116" text-anchor="end">{xp:,} / {nxt:,} XP</text>',
        f'<rect x="{bar_x}" y="124" width="{bar_w}" height="14" rx="7" fill="#1a1a33"/>',
        f'<rect x="{bar_x}" y="124" width="{max(bar_w * prog, 14):.1f}" height="14" rx="7" fill="url(#g1)"/>',
        # chips
        *chip_svg,
        # languages
        f'<text class="lab" x="{bar_x}" y="216">SKILL TREE</text>',
        *lang_svg,
        f'<text class="small" x="{bar_x + bar_w}" y="72" text-anchor="end">UPDATED {updated}</text>',
        "</svg>",
    ]
    return "\n".join(parts)


def main():
    data = collect()
    svg = render(data)
    os.makedirs(os.path.dirname(OUT) or ".", exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as fh:
        fh.write(svg)
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
