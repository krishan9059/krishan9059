#!/usr/bin/env python3
"""Generate Midnight-Navy SVG GitHub analytics widgets from live GitHub GraphQL data."""

from __future__ import annotations

import datetime as dt
import html
import json
import os
import urllib.request
from typing import Any

FONT_SANS = "'Segoe UI', 'Inter', -apple-system, BlinkMacSystemFont, Roboto, Helvetica, Arial, sans-serif"
FONT_MONO = "'JetBrains Mono', 'Fira Code', Consolas, 'SFMono-Regular', monospace"

LANG_COLORS = {
    "Python": "#38BDF8",
    "HTML": "#FF7849",
    "TypeScript": "#4169FF",
    "JavaScript": "#FACC15",
    "CSS": "#8B5CF6",
    "Jupyter Notebook": "#F97316",
    "C++": "#EC4899",
    "C": "#94A3B8",
    "Java": "#FB923C",
}


def fetch_graphql(query: str, variables: dict[str, Any], token: str) -> dict[str, Any]:
    payload = json.dumps({"query": query, "variables": variables}).encode("utf-8")
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "krishan9059-profile-analytics",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if "errors" in data:
        raise RuntimeError(f"GraphQL errors: {data['errors']}")
    return data["data"]


def gather_github_data(username: str, token: str) -> dict[str, Any]:
    now = dt.datetime.now(dt.timezone.utc)
    # First fetch basic user & 12-month contributions + repos
    base_query = """
    query($login: String!) {
      user(login: $login) {
        createdAt
        followers { totalCount }
        allRepos: repositories(ownerAffiliations: OWNER) {
          totalCount
        }
        publicRepos: repositories(first: 100, ownerAffiliations: OWNER, isFork: false, privacy: PUBLIC) {
          totalCount
          nodes {
            name
            stargazerCount
            forkCount
            languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
              edges {
                size
                node { name color }
              }
            }
          }
        }
        contributionsCollection {
          totalCommitContributions
          totalPullRequestContributions
          totalIssueContributions
          totalRepositoryContributions
          restrictedContributionsCount
          contributionCalendar {
            totalContributions
            weeks {
              contributionDays {
                date
                contributionCount
              }
            }
          }
        }
      }
    }
    """
    user = fetch_graphql(base_query, {"login": username}, token)["user"]
    created_year = int(user["createdAt"][:4])
    current_year = now.year

    # Build single aliased query across active years up to today for exact all-time streak & totals
    year_aliases = []
    for yr in range(created_year, current_year + 1):
        start = f"{yr}-01-01T00:00:00Z"
        end = now.strftime("%Y-%m-%dT23:59:59Z") if yr == current_year else f"{yr}-12-31T23:59:59Z"
        year_aliases.append(
            f'y{yr}: contributionsCollection(from: "{start}", to: "{end}") {{ '
            "contributionCalendar { totalContributions weeks { contributionDays { date contributionCount } } } }"
        )
    yearly_query = f"query($login: String!) {{ user(login: $login) {{ {' '.join(year_aliases)} }} }}"
    yearly_data = fetch_graphql(yearly_query, {"login": username}, token)["user"]

    day_map: dict[str, int] = {}
    for yr in range(created_year, current_year + 1):
        col = yearly_data.get(f"y{yr}", {}).get("contributionCalendar", {})
        for week in col.get("weeks", []):
            for day in week.get("contributionDays", []):
                day_map[day["date"]] = max(day_map.get(day["date"], 0), day["contributionCount"])

    return {
        "user": user,
        "day_map": day_map,
        "now": now,
        "username": username,
    }


def compute_streaks(day_map: dict[str, int], today_date: dt.date) -> tuple[int, int, str, str, int]:
    sorted_dates = sorted(d for d in day_map if dt.date.fromisoformat(d) <= today_date)
    total_all_time = sum(day_map[d] for d in sorted_dates)

    # Longest streak
    longest = 0
    longest_start = ""
    longest_end = ""
    cur = 0
    cur_start = ""
    prev_d: dt.date | None = None
    for d_str in sorted_dates:
        cnt = day_map[d_str]
        d = dt.date.fromisoformat(d_str)
        if cnt > 0:
            if prev_d and (d - prev_d).days == 1 and cur > 0:
                cur += 1
            else:
                cur = 1
                cur_start = d_str
            if cur > longest:
                longest = cur
                longest_start = cur_start
                longest_end = d_str
        else:
            cur = 0
        prev_d = d

    # Current streak (walk backwards from today; allow today==0 if yesterday>0)
    curr_streak = 0
    curr_end = ""
    curr_start = ""
    check_day = today_date
    if day_map.get(check_day.isoformat(), 0) == 0:
        yesterday = check_day - dt.timedelta(days=1)
        if day_map.get(yesterday.isoformat(), 0) > 0:
            check_day = yesterday

    while day_map.get(check_day.isoformat(), 0) > 0:
        if curr_streak == 0:
            curr_end = check_day.isoformat()
        curr_start = check_day.isoformat()
        curr_streak += 1
        check_day -= dt.timedelta(days=1)

    curr_range = f"{curr_start} → {curr_end}" if curr_streak else "No active streak"
    long_range = f"{longest_start} → {longest_end}" if longest else "None"
    return total_all_time, curr_streak, curr_range, long_range, longest


def render_github_stats(data: dict[str, Any]) -> str:
    u = data["user"]
    now = data["now"]
    day_map = data["day_map"]
    total_all_time, curr_streak, _, _, longest_streak = compute_streaks(day_map, now.date())

    cc = u["contributionsCollection"]
    contribs_12m = cc["contributionCalendar"]["totalContributions"]
    public_commits_12m = cc["totalCommitContributions"]
    private_contribs_12m = cc["restrictedContributionsCount"]
    prs = cc["totalPullRequestContributions"]
    issues = cc["totalIssueContributions"]
    followers = u["followers"]["totalCount"]
    public_repos = len(u["publicRepos"]["nodes"])
    total_stars = sum(r["stargazerCount"] for r in u["publicRepos"]["nodes"])
    total_forks = sum(r["forkCount"] for r in u["publicRepos"]["nodes"])

    tiles = [
        ("TOTAL CONTRIBUTIONS", f"{total_all_time}", f"{contribs_12m} in last 12 months", "#38BDF8", 26, 98),
        ("COMMITS (12 MONTHS)", f"{public_commits_12m + private_contribs_12m}", f"{public_commits_12m} public · {private_contribs_12m} private", "#4169FF", 308, 98),
        ("PUBLIC REPOSITORIES", f"{public_repos}", f"{total_stars} stars · {total_forks} forks", "#8B5CF6", 26, 168),
        ("STREAK & COMMUNITY", f"{curr_streak}d", f"Longest {longest_streak}d · {followers} followers", "#FF7849", 308, 168),
    ]

    tiles_svg = []
    for label, val, sub, col, tx, ty in tiles:
        tiles_svg.append(
            f'<rect x="{tx}" y="{ty}" width="266" height="58" rx="12" fill="#101730" stroke="{col}" stroke-opacity="0.4" stroke-width="1.2"/>'
            f'<text x="{tx + 14}" y="{ty + 20}" font-family="{FONT_MONO}" font-size="10" font-weight="700" letter-spacing="0.7" fill="{col}">{html.escape(label)}</text>'
            f'<text x="{tx + 14}" y="{ty + 44}" font-family="{FONT_SANS}" font-size="21" font-weight="800" fill="#F8FAFC">{html.escape(val)}</text>'
            f'<text x="{tx + 252}" y="{ty + 43}" text-anchor="end" font-family="{FONT_SANS}" font-size="11" fill="#94A3B8">{html.escape(sub)}</text>'
        )

    updated = now.strftime("%Y-%m-%d UTC")
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="600" height="250" viewBox="0 0 600 250" fill="none">
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="600" y2="250" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#090B16"/>
      <stop offset="60%" stop-color="#0D142B"/>
      <stop offset="100%" stop-color="#13102A"/>
    </linearGradient>
    <linearGradient id="border" x1="0" y1="0" x2="600" y2="250" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#4169FF"/>
      <stop offset="55%" stop-color="#8B5CF6"/>
      <stop offset="100%" stop-color="#38BDF8"/>
    </linearGradient>
  </defs>
  <rect x="1.5" y="1.5" width="597" height="247" rx="18" fill="url(#bg)" stroke="url(#border)" stroke-width="2"/>
  <rect x="26" y="22" width="42" height="42" rx="11" fill="#131C3A" stroke="#4169FF" stroke-opacity="0.75"/>
  <path d="M38 50V44M47 50V36M56 50V40" stroke="#38BDF8" stroke-width="2.6" stroke-linecap="round"/>
  <text x="80" y="37" font-family="{FONT_MONO}" font-size="11" font-weight="700" letter-spacing="0.9" fill="#38BDF8">LIVE GITHUB ANALYTICS • @{html.escape(data["username"].upper())}</text>
  <text x="80" y="60" font-family="{FONT_SANS}" font-size="21" font-weight="800" fill="#F8FAFC">GitHub Statistics</text>
  <text x="574" y="40" text-anchor="end" font-family="{FONT_MONO}" font-size="10.5" fill="#94A3B8">Synced {updated}</text>
  <path d="M26 80H574" stroke="#4169FF" stroke-opacity="0.3" stroke-width="1.5"/>
  {''.join(tiles_svg)}
</svg>'''


def render_top_languages(data: dict[str, Any]) -> str:
    repos = data["user"]["publicRepos"]["nodes"]
    now = data["now"]
    lang_totals: dict[str, int] = {}
    lang_colors: dict[str, str] = {}
    for repo in repos:
        for edge in repo["languages"]["edges"]:
            name = edge["node"]["name"]
            size = edge["size"]
            lang_totals[name] = lang_totals.get(name, 0) + size
            lang_colors[name] = LANG_COLORS.get(name, edge["node"].get("color") or "#38BDF8")

    total_bytes = sum(lang_totals.values()) or 1
    sorted_langs = sorted(lang_totals.items(), key=lambda x: x[1], reverse=True)
    top = sorted_langs[:6]
    other_bytes = sum(sz for _, sz in sorted_langs[6:])
    if other_bytes > 0 and len(top) == 6:
        # Keep top 5 + Other if significant, or keep top 6 clean
        pass

    # Segmented progress bar across x=26..574 (width 548)
    bar_w = 548.0
    bar_segments = []
    bx = 26.0
    top_sum = sum(sz for _, sz in top) or 1
    for name, sz in top:
        seg_w = max(4.0, (sz / top_sum) * bar_w)
        col = lang_colors[name]
        bar_segments.append(f'<rect x="{bx:.2f}" y="98" width="{seg_w:.2f}" height="14" fill="{col}"/>')
        bx += seg_w

    legend_items = []
    for idx, (name, sz) in enumerate(top):
        pct = (sz / total_bytes) * 100.0
        col = lang_colors[name]
        col_i = idx % 2
        row_i = idx // 2
        lx = 26 + col_i * 282
        ly = 132 + row_i * 34
        kb = sz / 1024.0
        size_str = f"{kb:.1f} KB" if kb < 1024 else f"{kb / 1024:.2f} MB"
        legend_items.append(
            f'<rect x="{lx}" y="{ly}" width="266" height="26" rx="8" fill="#101730" stroke="{col}" stroke-opacity="0.32" stroke-width="1"/>'
            f'<circle cx="{lx + 14}" cy="{ly + 13}" r="5" fill="{col}"/>'
            f'<text x="{lx + 27}" y="{ly + 17}" font-family="{FONT_SANS}" font-size="13" font-weight="600" fill="#F8FAFC">{html.escape(name)}</text>'
            f'<text x="{lx + 254}" y="{ly + 17}" text-anchor="end" font-family="{FONT_MONO}" font-size="11.5" font-weight="700" fill="{col}">{pct:.1f}% <tspan fill="#64748B" font-weight="400">({size_str})</tspan></text>'
        )

    updated = now.strftime("%Y-%m-%d UTC")
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="600" height="250" viewBox="0 0 600 250" fill="none">
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="600" y2="250" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#090B16"/>
      <stop offset="60%" stop-color="#10142D"/>
      <stop offset="100%" stop-color="#17102E"/>
    </linearGradient>
    <linearGradient id="border" x1="0" y1="0" x2="600" y2="250" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#8B5CF6"/>
      <stop offset="50%" stop-color="#4169FF"/>
      <stop offset="100%" stop-color="#FF7849"/>
    </linearGradient>
    <clipPath id="barClip">
      <rect x="26" y="98" width="548" height="14" rx="7"/>
    </clipPath>
  </defs>
  <rect x="1.5" y="1.5" width="597" height="247" rx="18" fill="url(#bg)" stroke="url(#border)" stroke-width="2"/>
  <rect x="26" y="22" width="42" height="42" rx="11" fill="#1B1536" stroke="#8B5CF6" stroke-opacity="0.75"/>
  <path d="M40 37L34 43L40 49M54 37L60 43L54 49M49 35L45 51" stroke="#C4B5FD" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>
  <text x="80" y="37" font-family="{FONT_MONO}" font-size="11" font-weight="700" letter-spacing="0.9" fill="#C4B5FD">PUBLIC REPOSITORIES • CODE VOLUME</text>
  <text x="80" y="60" font-family="{FONT_SANS}" font-size="21" font-weight="800" fill="#F8FAFC">Most Used Languages</text>
  <text x="574" y="40" text-anchor="end" font-family="{FONT_MONO}" font-size="10.5" fill="#94A3B8">Synced {updated}</text>
  <path d="M26 80H574" stroke="#8B5CF6" stroke-opacity="0.3" stroke-width="1.5"/>
  <rect x="26" y="98" width="548" height="14" rx="7" fill="#131B36"/>
  <g clip-path="url(#barClip)">
    {''.join(bar_segments)}
  </g>
  {''.join(legend_items)}
</svg>'''


def render_streak_stats(data: dict[str, Any]) -> str:
    now = data["now"]
    today = now.date()
    day_map = data["day_map"]
    total_all_time, curr_streak, curr_range, long_range, longest = compute_streaks(day_map, today)

    created_date = data["user"]["createdAt"][:10]
    created_fmt = dt.date.fromisoformat(created_date).strftime("%b %d, %Y")
    today_fmt = today.strftime("%b %d, %Y")

    def fmt_range(r_str: str) -> str:
        if "→" not in r_str:
            return r_str
        a, b = [s.strip() for s in r_str.split("→")]
        da = dt.date.fromisoformat(a).strftime("%b %d, %Y")
        db = dt.date.fromisoformat(b).strftime("%b %d, %Y")
        return f"{da} – {db}"

    curr_fmt = fmt_range(curr_range)
    long_fmt = fmt_range(long_range)
    updated = now.strftime("%Y-%m-%d UTC")

    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="212" viewBox="0 0 1200 212" fill="none">
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="1200" y2="212" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#090B16"/>
      <stop offset="50%" stop-color="#0E152E"/>
      <stop offset="100%" stop-color="#13102A"/>
    </linearGradient>
    <linearGradient id="border" x1="0" y1="0" x2="1200" y2="0" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#38BDF8"/>
      <stop offset="50%" stop-color="#4169FF"/>
      <stop offset="100%" stop-color="#FF7849"/>
    </linearGradient>
    <linearGradient id="ringGrad" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#38BDF8"/>
      <stop offset="50%" stop-color="#4169FF"/>
      <stop offset="100%" stop-color="#8B5CF6"/>
    </linearGradient>
    <radialGradient id="ringGlow" cx="50%" cy="50%" r="50%">
      <stop offset="0%" stop-color="#4169FF" stop-opacity="0.28"/>
      <stop offset="100%" stop-color="#4169FF" stop-opacity="0"/>
    </radialGradient>
  </defs>
  <rect x="1.5" y="1.5" width="1197" height="209" rx="18" fill="url(#bg)" stroke="url(#border)" stroke-width="2"/>

  <!-- Left Column: Total Contributions -->
  <text x="200" y="54" text-anchor="middle" font-family="{FONT_MONO}" font-size="11.5" font-weight="700" letter-spacing="1" fill="#38BDF8">TOTAL CONTRIBUTIONS</text>
  <text x="200" y="114" text-anchor="middle" font-family="{FONT_SANS}" font-size="46" font-weight="800" fill="#F8FAFC">{total_all_time}</text>
  <text x="200" y="150" text-anchor="middle" font-family="{FONT_SANS}" font-size="13" fill="#94A3B8">{created_fmt} – {today_fmt}</text>

  <!-- Vertical Dividers -->
  <path d="M400 32V168" stroke="#4169FF" stroke-opacity="0.3" stroke-width="1.5"/>
  <path d="M800 32V168" stroke="#4169FF" stroke-opacity="0.3" stroke-width="1.5"/>

  <!-- Center Column: Current Streak Ring -->
  <circle cx="600" cy="96" r="68" fill="url(#ringGlow)"/>
  <circle cx="600" cy="92" r="46" fill="#0B1124" stroke="url(#ringGrad)" stroke-width="4"/>
  <!-- Flame Badge -->
  <circle cx="600" cy="46" r="14" fill="#090B16"/>
  <path d="M600 35C600 35 607 41.5 607 47C607 50.8 603.9 54 600 54C596.1 54 593 50.8 593 47C593 44.3 594.6 41.6 596.2 40C596.2 42 597.4 43 598.5 43C598.5 40 600 35 600 35Z" fill="#FF7849"/>
  <text x="600" y="102" text-anchor="middle" font-family="{FONT_SANS}" font-size="34" font-weight="800" fill="#F8FAFC">{curr_streak}</text>
  <text x="600" y="121" text-anchor="middle" font-family="{FONT_MONO}" font-size="10.5" font-weight="700" fill="#38BDF8">DAYS</text>
  <text x="600" y="156" text-anchor="middle" font-family="{FONT_SANS}" font-size="14" font-weight="700" fill="#F8FAFC">Current Streak</text>
  <text x="600" y="177" text-anchor="middle" font-family="{FONT_MONO}" font-size="11.5" fill="#94A3B8">{curr_fmt}</text>

  <!-- Right Column: Longest Streak -->
  <text x="1000" y="54" text-anchor="middle" font-family="{FONT_MONO}" font-size="11.5" font-weight="700" letter-spacing="1" fill="#FF7849">LONGEST STREAK</text>
  <text x="1000" y="114" text-anchor="middle" font-family="{FONT_SANS}" font-size="46" font-weight="800" fill="#F8FAFC">{longest}d</text>
  <text x="1000" y="150" text-anchor="middle" font-family="{FONT_SANS}" font-size="13" fill="#94A3B8">{long_fmt}</text>
  <text x="1168" y="180" text-anchor="end" font-family="{FONT_MONO}" font-size="10" fill="#64748B">Synced {updated}</text>
</svg>'''


def render_activity_graph(data: dict[str, Any]) -> str:
    now = data["now"]
    today = now.date()
    day_map = data["day_map"]
    total_all_time, curr_streak, _, _, _ = compute_streaks(day_map, today)

    # Last 31 days
    days = [today - dt.timedelta(days=i) for i in range(30, -1, -1)]
    counts = [day_map.get(d.isoformat(), 0) for d in days]
    max_cnt = max(max(counts), 4)
    # Round max_cnt up nicely to a multiple of 4
    y_max = ((max_cnt + 3) // 4) * 4

    total_31d = sum(counts)
    peak_cnt = max(counts)
    peak_idx = counts.index(peak_cnt)
    peak_date = days[peak_idx].strftime("%b %d")

    x0, x1 = 64.0, 1156.0
    y0, y1 = 92.0, 240.0
    w = x1 - x0
    h = y1 - y0
    n = len(days)

    pts = []
    for i, c in enumerate(counts):
        px = x0 + (i / (n - 1)) * w
        py = y1 - (c / y_max) * h
        pts.append((px, py, c, days[i]))

    # Smooth Catmull-Rom / cubic Bezier path
    path_d = f"M {pts[0][0]:.2f} {pts[0][1]:.2f}"
    for i in range(len(pts) - 1):
        p0 = pts[max(i - 1, 0)]
        p1 = pts[i]
        p2 = pts[i + 1]
        p3 = pts[min(i + 2, len(pts) - 1)]
        cp1x = p1[0] + (p2[0] - p0[0]) / 6.0
        cp1y = max(y0 - 4, min(y1, p1[1] + (p2[1] - p0[1]) / 6.0))
        cp2x = p2[0] - (p3[0] - p1[0]) / 6.0
        cp2y = max(y0 - 4, min(y1, p2[1] - (p3[1] - p1[1]) / 6.0))
        path_d += f" C {cp1x:.2f} {cp1y:.2f}, {cp2x:.2f} {cp2y:.2f}, {p2[0]:.2f} {p2[1]:.2f}"

    area_d = path_d + f" L {pts[-1][0]:.2f} {y1:.2f} L {pts[0][0]:.2f} {y1:.2f} Z"

    # Y-axis horizontal gridlines
    grid_svg = []
    for step in range(5):
        val = int((y_max / 4) * step)
        gy = y1 - (val / y_max) * h
        grid_svg.append(
            f'<line x1="{x0}" y1="{gy:.1f}" x2="{x1}" y2="{gy:.1f}" stroke="#334155" stroke-opacity="0.45" stroke-dasharray="4 4"/>'
            f'<text x="{x0 - 12}" y="{gy + 4:.1f}" text-anchor="end" font-family="{FONT_MONO}" font-size="10.5" fill="#94A3B8">{val}</text>'
        )

    # X-axis date ticks (every 5 days)
    xticks_svg = []
    for i in range(0, n, 5):
        px, _, _, d = pts[i]
        xticks_svg.append(
            f'<text x="{px:.1f}" y="{y1 + 22}" text-anchor="middle" font-family="{FONT_MONO}" font-size="10.5" fill="#94A3B8">{d.strftime("%b %d")}</text>'
        )

    # Points & active count callouts
    dots_svg = []
    for i, (px, py, c, d) in enumerate(pts):
        if i == peak_idx and c > 0:
            dots_svg.append(
                f'<circle cx="{px:.2f}" cy="{py:.2f}" r="8" fill="#FF7849" fill-opacity="0.25"/>'
                f'<circle cx="{px:.2f}" cy="{py:.2f}" r="4.5" fill="#FF7849" stroke="#F8FAFC" stroke-width="1.5"/>'
                f'<rect x="{px - 22:.2f}" y="{py - 28:.2f}" width="44" height="18" rx="9" fill="#FF7849"/>'
                f'<text x="{px:.2f}" y="{py - 15.5:.2f}" text-anchor="middle" font-family="{FONT_MONO}" font-size="10" font-weight="700" fill="#090B16">{c}</text>'
            )
        elif c > 0:
            dots_svg.append(
                f'<circle cx="{px:.2f}" cy="{py:.2f}" r="3.5" fill="#38BDF8" stroke="#090B16" stroke-width="1.5"/>'
            )
        else:
            dots_svg.append(
                f'<circle cx="{px:.2f}" cy="{py:.2f}" r="2.2" fill="#334155"/>'
            )

    updated = now.strftime("%Y-%m-%d UTC")
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="290" viewBox="0 0 1200 290" fill="none">
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="1200" y2="290" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#090B16"/>
      <stop offset="50%" stop-color="#0E152E"/>
      <stop offset="100%" stop-color="#13102A"/>
    </linearGradient>
    <linearGradient id="border" x1="0" y1="0" x2="1200" y2="0" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#4169FF"/>
      <stop offset="50%" stop-color="#8B5CF6"/>
      <stop offset="100%" stop-color="#FF7849"/>
    </linearGradient>
    <linearGradient id="lineGrad" x1="64" y1="0" x2="1156" y2="0" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#38BDF8"/>
      <stop offset="55%" stop-color="#4169FF"/>
      <stop offset="100%" stop-color="#8B5CF6"/>
    </linearGradient>
    <linearGradient id="areaGrad" x1="0" y1="90" x2="0" y2="240" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#4169FF" stop-opacity="0.42"/>
      <stop offset="65%" stop-color="#8B5CF6" stop-opacity="0.14"/>
      <stop offset="100%" stop-color="#090B16" stop-opacity="0"/>
    </linearGradient>
  </defs>
  <rect x="1.5" y="1.5" width="1197" height="287" rx="18" fill="url(#bg)" stroke="url(#border)" stroke-width="2"/>
  <text x="32" y="36" font-family="{FONT_MONO}" font-size="11" font-weight="700" letter-spacing="0.9" fill="#38BDF8">REAL-TIME GITHUB CONTRIBUTION TIMELINE • LAST 31 DAYS</text>
  <text x="32" y="61" font-family="{FONT_SANS}" font-size="22" font-weight="800" fill="#F8FAFC">Contribution Activity Graph</text>
  <text x="1168" y="37" text-anchor="end" font-family="{FONT_MONO}" font-size="11.5" fill="#E2E8F0">31-Day Total: <tspan fill="#38BDF8" font-weight="700">{total_31d}</tspan>  •  Peak: <tspan fill="#FF7849" font-weight="700">{peak_cnt}/day ({peak_date})</tspan>  •  Active Streak: <tspan fill="#8B5CF6" font-weight="700">{curr_streak}d</tspan></text>
  <text x="1168" y="58" text-anchor="end" font-family="{FONT_MONO}" font-size="10.5" fill="#94A3B8">All-Time Contributions: {total_all_time}  •  Synced {updated}</text>
  <path d="M32 76H1168" stroke="#4169FF" stroke-opacity="0.28" stroke-width="1.2"/>
  {''.join(grid_svg)}
  {''.join(xticks_svg)}
  <path d="{area_d}" fill="url(#areaGrad)"/>
  <path d="{path_d}" stroke="url(#lineGrad)" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>
  {''.join(dots_svg)}
</svg>'''


def main() -> None:
    token = os.environ.get("GITHUB_TOKEN")
    if not token:
        raise RuntimeError("GITHUB_TOKEN environment variable is required")
    username = os.environ.get("GITHUB_USERNAME") or os.environ.get("GITHUB_REPOSITORY_OWNER") or "krishan9059"
    out_dir = os.environ.get("OUTPUT_DIR", "dist")
    os.makedirs(out_dir, exist_ok=True)

    data = gather_github_data(username, token)

    outputs = {
        "github-stats.svg": render_github_stats(data),
        "top-languages.svg": render_top_languages(data),
        "streak-stats.svg": render_streak_stats(data),
        "activity-graph.svg": render_activity_graph(data),
    }
    for fname, content in outputs.items():
        path = os.path.join(out_dir, fname)
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
        print(f"Generated {path} ({len(content)} bytes)")


if __name__ == "__main__":
    main()
