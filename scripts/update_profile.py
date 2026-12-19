#!/usr/bin/env python3
"""Auto-update GitHub profile stats SVGs and dynamic project tables.

Zero third-party dependencies. Reads public data from the GitHub API and
updates:
  - assets/stats-dark.svg
  - assets/stats-light.svg
  - README.md (between <!-- PROJECTS:START --> and <!-- PROJECTS:END -->)
"""

from __future__ import annotations

import base64
import datetime as dt
import html
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
README_PATH = ROOT / "README.md"
STATS_DARK_PATH = ROOT / "assets" / "stats-dark.svg"
STATS_LIGHT_PATH = ROOT / "assets" / "stats-light.svg"

USERNAME = os.environ.get("GITHUB_USER") or os.environ.get("GITHUB_REPOSITORY_OWNER") or "k08255-lxm"
TOKEN = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""

PROJECTS_START = "<!-- PROJECTS:START -->"
PROJECTS_END = "<!-- PROJECTS:END -->"
BADGES_START = "<!-- BADGES:START -->"
BADGES_END = "<!-- BADGES:END -->"

LANG_COLORS = {
    "JavaScript": "#f1e05a",
    "TypeScript": "#3178c6",
    "Python": "#3572A5",
    "Go": "#00ADD8",
    "Kotlin": "#A97BFF",
    "Shell": "#89e051",
    "HTML": "#e34c26",
    "CSS": "#563d7c",
    "C#": "#178600",
    "Java": "#b07219",
    "Rust": "#dea584",
    "C++": "#f34b7d",
    "C": "#555555",
    "Vue": "#41b883",
    "Swift": "#F05138",
    "PowerShell": "#012456",
    "Other": "#8b949e",
}

THEMES = {
    "dark": {
        "bg_start": "#0d1117",
        "bg_end": "#111827",
        "border": "#30363d",
        "divider": "#21262d",
        "tile_bg": "#161b22",
        "tile_border": "#262c36",
        "text": "#f0f6fc",
        "muted": "#8b949e",
        "accent": "#58a6ff",
        "bar_bg": "#21262d",
        "tag_bg": "#1f2937",
        "tag_text": "#93c5fd",
        "badge_dot": "#3fb950",
    },
    "light": {
        "bg_start": "#ffffff",
        "bg_end": "#f8fafc",
        "border": "#d0d7de",
        "divider": "#e5e7eb",
        "tile_bg": "#f6f8fa",
        "tile_border": "#e2e8f0",
        "text": "#1f2328",
        "muted": "#57606a",
        "accent": "#0969da",
        "bar_bg": "#eaeef2",
        "tag_bg": "#eff6ff",
        "tag_text": "#1d4ed8",
        "badge_dot": "#1a7f37",
    },
}


def api_request(url: str, payload: dict | None = None) -> dict | list:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"{USERNAME}-profile-updater",
    }
    if TOKEN:
        headers["Authorization"] = f"Bearer {TOKEN}"
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method="POST" if data else "GET")
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_user() -> dict:
    return api_request(f"https://api.github.com/users/{USERNAME}")  # type: ignore[return-value]


def fetch_public_repos() -> list[dict]:
    repos: list[dict] = []
    page = 1
    while True:
        batch = api_request(
            f"https://api.github.com/users/{USERNAME}/repos?type=owner&sort=pushed&per_page=100&page={page}"
        )
        if not isinstance(batch, list) or not batch:
            break
        repos.extend(batch)
        if len(batch) < 100:
            break
        page += 1
    return [r for r in repos if not r.get("private")]


def fetch_contributions() -> int | None:
    if not TOKEN:
        return None
    query = """
    query($login: String!) {
      user(login: $login) {
        contributionsCollection {
          contributionCalendar {
            totalContributions
          }
        }
      }
    }
    """
    try:
        resp = api_request(
            "https://api.github.com/graphql",
            {"query": query, "variables": {"login": USERNAME}},
        )
        if isinstance(resp, dict) and not resp.get("errors"):
            return int(
                resp["data"]["user"]["contributionsCollection"]["contributionCalendar"]["totalContributions"]
            )
    except Exception:
        return None
    return None


def extract_previous_contributions() -> int | None:
    if not STATS_DARK_PATH.exists():
        return None
    text = STATS_DARK_PATH.read_text(encoding="utf-8")
    m = re.search(r'id="metric-contrib"[^>]*>(\d+)<', text)
    return int(m.group(1)) if m else None


def fetch_readme_summary(repo_name: str) -> str:
    try:
        resp = api_request(f"https://api.github.com/repos/{USERNAME}/{repo_name}/readme")
        if not isinstance(resp, dict) or not resp.get("content"):
            return ""
        raw = base64.b64decode(resp["content"]).decode("utf-8", errors="ignore")
    except Exception:
        return ""

    para_lines: list[str] = []
    for line in raw.splitlines():
        s = line.strip()
        if not s:
            if para_lines:
                break
            continue
        if s.startswith(("#", "![", "[![", "<", ">", "---", "===", "```", "|", "-", "*")):
            if para_lines:
                break
            continue
        # Strip inline markdown links/code/bold
        s = re.sub(r"!\[[^\]]*\]\([^)]+\)", "", s)
        s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)
        s = s.replace("`", "").replace("**", "").replace("__", "").strip()
        if s:
            para_lines.append(s)

    if not para_lines:
        return ""
    joined = para_lines[0]
    for nxt in para_lines[1:]:
        prev_cjk = bool(re.search(r"[\u4e00-\u9fff]$", joined))
        next_cjk = bool(re.match(r"^[\u4e00-\u9fff]", nxt))
        sep = "" if (prev_cjk and next_cjk) else " "
        joined = f"{joined}{sep}{nxt}"
    # Prefer the first complete sentence for clean table display
    first_sentence = re.split(r"(?<=[。！？!?])", joined)[0].strip()
    s = first_sentence if len(first_sentence) >= 8 else joined
    if len(s) > 78:
        s = s[:75].rstrip() + "…"
    return s


def get_description(repo: dict) -> str:
    desc = (repo.get("description") or "").strip()
    if desc:
        return desc.replace("|", "｜")
    summary = fetch_readme_summary(repo["name"])
    return summary.replace("|", "｜") if summary else "开源项目"


def render_stats_svg(theme_name: str, metrics: dict, languages: list[tuple[str, int, float]], updated_date: str) -> str:
    t = THEMES[theme_name]
    w, h = 1200, 212

    metric_items = [
        ("metric-own", "原创公开仓库", str(metrics["own_repos"]), "不含 Fork 与主页仓库"),
        ("metric-public", "公开仓库总数", str(metrics["public_repos"]), f"含 {metrics['fork_repos']} 个 Fork"),
        ("metric-stars", "累计 Stars", str(metrics["stars"]), "来自所有公开仓库"),
        ("metric-forks", "累计 Forks", str(metrics["forks"]), "社区复用与二次开发"),
        (
            "metric-contrib",
            "近一年贡献",
            str(metrics["contributions"]) if metrics["contributions"] is not None else "—",
            f"GitHub · 自 {metrics['since_year']} 年",
        ),
    ]

    tile_gap = 14
    pad_x = 28
    tile_w = (w - pad_x * 2 - tile_gap * (len(metric_items) - 1)) / len(metric_items)
    tiles_svg = []
    for idx, (mid, label, value, sub) in enumerate(metric_items):
        x = pad_x + idx * (tile_w + tile_gap)
        tiles_svg.append(
            f"""    <g transform="translate({x:.1f}, 48)">
      <rect width="{tile_w:.1f}" height="82" rx="10" fill="{t['tile_bg']}" stroke="{t['tile_border']}" stroke-width="1"/>
      <text x="16" y="26" class="sans" font-size="12" font-weight="500" fill="{t['muted']}">{html.escape(label)}</text>
      <text id="{mid}" x="16" y="56" class="sans" font-size="27" font-weight="700" fill="{t['text']}">{html.escape(value)}</text>
      <text x="16" y="72" class="sans" font-size="10.5" fill="{t['muted']}">{html.escape(sub)}</text>
    </g>"""
        )

    # Language stacked bar
    bar_x = pad_x
    bar_y = 156
    bar_w = w - pad_x * 2
    bar_h = 10
    bar_segments = []
    cur_x = bar_x
    for i, (lang, count, pct) in enumerate(languages):
        seg_w = (bar_w - (cur_x - bar_x)) if i == len(languages) - 1 else bar_w * (pct / 100.0)
        color = LANG_COLORS.get(lang, LANG_COLORS["Other"])
        bar_segments.append(
            f'      <rect x="{cur_x:.2f}" y="{bar_y}" width="{max(seg_w, 0):.2f}" height="{bar_h}" fill="{color}"/>'
        )
        cur_x += seg_w

    # Language legend (fixed evenly spaced columns so items never overlap or overflow)
    legend_svg = []
    if languages:
        col_w = (w - pad_x * 2) / max(len(languages), 1)
        for i, (lang, count, pct) in enumerate(languages):
            lx = pad_x + i * col_w
            color = LANG_COLORS.get(lang, LANG_COLORS["Other"])
            legend_svg.append(
                f"""    <g transform="translate({lx:.1f}, 186)">
      <circle cx="5" cy="-4" r="4.2" fill="{color}"/>
      <text x="15" y="0" class="mono" font-size="11.5" fill="{t['text']}">{html.escape(lang)} <tspan fill="{t['muted']}">{pct:.1f}% ({count})</tspan></text>
    </g>"""
            )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="{USERNAME} GitHub Stats">
  <defs>
    <linearGradient id="cardBg" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="{t['bg_start']}"/>
      <stop offset="100%" stop-color="{t['bg_end']}"/>
    </linearGradient>
    <clipPath id="barClip">
      <rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="{bar_h}" rx="5"/>
    </clipPath>
    <style>
      .sans {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', 'PingFang SC', 'Hiragino Sans GB', 'Microsoft YaHei', 'Noto Sans CJK SC', sans-serif; }}
      .mono {{ font-family: 'JetBrains Mono', 'SFMono-Regular', Consolas, 'Liberation Mono', Menlo, monospace; }}
    </style>
  </defs>

  <rect x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" rx="14" fill="url(#cardBg)" stroke="{t['border']}" stroke-width="1"/>

  <!-- Header -->
  <circle cx="34" cy="24" r="4" fill="{t['badge_dot']}"/>
  <text x="46" y="28.5" class="sans" font-size="13.5" font-weight="600" fill="{t['text']}">GitHub 实时概览</text>
  <text x="150" y="28" class="mono" font-size="11" fill="{t['muted']}">·  按原创公开仓库自动统计</text>
  <text x="{w - 28}" y="28" text-anchor="end" class="mono" font-size="11" fill="{t['muted']}">Updated via Actions · {updated_date}</text>

  <!-- Metrics Grid -->
{chr(10).join(tiles_svg)}

  <!-- Language Bar -->
  <g clip-path="url(#barClip)">
    <rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="{bar_h}" fill="{t['bar_bg']}"/>
{chr(10).join(bar_segments)}
  </g>

  <!-- Language Legend -->
{chr(10).join(legend_svg)}
</svg>
"""


def format_repo_row(repo: dict, desc: str) -> str:
    name = repo["name"]
    url = repo["html_url"]
    lang = repo.get("language") or "Other"
    pushed = (repo.get("pushed_at") or "")[:10]
    star_badge = (
        f"![Stars](https://img.shields.io/github/stars/{USERNAME}/{urllib.parse.quote(name)}"
        f"?style=flat-square&label=%E2%98%85&color=f59e0b&labelColor=24292f)"
    )
    return f"| [**{name}**]({url}) | {desc} | `{lang}` | {pushed} | [{star_badge}]({url}/stargazers) |"


def render_projects_markdown(own_repos: list[dict], descriptions: dict[str, str]) -> str:
    active = [r for r in own_repos if not r.get("archived")]

    # Featured: sort by stars desc, forks desc, pushed_at desc
    featured = sorted(
        active,
        key=lambda r: (r.get("stargazers_count", 0), r.get("forks_count", 0), r.get("pushed_at", "")),
        reverse=True,
    )[:6]
    featured_names = {r["name"] for r in featured}

    # Recent: latest pushed not already in featured (fallback to all active if small)
    recent_pool = [r for r in active if r["name"] not in featured_names]
    recent = sorted(recent_pool, key=lambda r: r.get("pushed_at", ""), reverse=True)[:5]

    lines = [
        "### 🏆 热门与重点项目",
        "",
        "> 自动按 Stars、Forks 与最近活跃度排序，无需手动维护。",
        "",
        "| 项目 | 简介 | 语言 | 最近更新 | Stars |",
        "| :--- | :--- | :---: | :---: | :---: |",
    ]
    for r in featured:
        lines.append(format_repo_row(r, descriptions[r["name"]]))

    if recent:
        lines.extend(
            [
                "",
                "### 🕒 最近活跃",
                "",
                "| 项目 | 简介 | 语言 | 最近更新 | Stars |",
                "| :--- | :--- | :---: | :---: | :---: |",
            ]
        )
        for r in recent:
            lines.append(format_repo_row(r, descriptions[r["name"]]))

    # Remaining repos in collapsible index
    shown_names = featured_names | {r["name"] for r in recent}
    others = sorted(
        [r for r in own_repos if r["name"] not in shown_names],
        key=lambda r: r.get("pushed_at", ""),
        reverse=True,
    )
    if others:
        lines.extend(
            [
                "",
                f"<details>",
                f"<summary><strong>📦 查看其余 {len(others)} 个原创公开仓库</strong></summary>",
                "",
                "| 项目 | 简介 | 语言 | 最近更新 | Stars |",
                "| :--- | :--- | :---: | :---: | :---: |",
            ]
        )
        for r in others:
            lines.append(format_repo_row(r, descriptions[r["name"]]))
        lines.extend(["", "</details>"])

    return "\n".join(lines)


def render_top_badges(metrics: dict) -> str:
    return (
        f"[![GitHub Followers](https://img.shields.io/github/followers/{USERNAME}"
        f"?style=flat-square&logo=github&label=Followers&color=2563eb&labelColor=1f2937)](https://github.com/{USERNAME}?tab=followers)\n"
        f"[![Original Repos](https://img.shields.io/badge/Original%20Repos-{metrics['own_repos']}-0ea5e9"
        f"?style=flat-square&labelColor=1f2937)](https://github.com/{USERNAME}?tab=repositories&type=source)\n"
        f"[![Total Stars](https://img.shields.io/github/stars/{USERNAME}"
        f"?affiliations=OWNER&style=flat-square&label=Stars&color=f59e0b&labelColor=1f2937)](https://github.com/{USERNAME}?tab=repositories)\n"
        f"[![Since {metrics['since_year']}](https://img.shields.io/badge/Since-{metrics['since_year']}-10b981"
        f"?style=flat-square&labelColor=1f2937)](https://github.com/{USERNAME})"
    )


def replace_block(content: str, start_marker: str, end_marker: str, new_block: str) -> str:
    pattern = re.compile(
        re.escape(start_marker) + r".*?" + re.escape(end_marker),
        re.DOTALL,
    )
    replacement = f"{start_marker}\n{new_block}\n{end_marker}"
    if not pattern.search(content):
        raise ValueError(f"Markers not found in README.md: {start_marker} ... {end_marker}")
    return pattern.sub(replacement, content, count=1)


def strip_date_for_compare(svg: str) -> str:
    return re.sub(r"Updated via Actions · \d{4}-\d{2}-\d{2}", "Updated via Actions · DATE", svg)


def write_if_changed(path: Path, new_content: str, ignore_date: bool = False) -> bool:
    if path.exists():
        old = path.read_text(encoding="utf-8")
        if ignore_date:
            if strip_date_for_compare(old) == strip_date_for_compare(new_content):
                return False
        elif old == new_content:
            return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(new_content, encoding="utf-8", newline="\n")
    return True


def main() -> int:
    user = fetch_user()
    all_repos = fetch_public_repos()
    own_repos = [
        r for r in all_repos
        if not r.get("fork") and r.get("name", "").lower() != USERNAME.lower()
    ]
    fork_repos = [r for r in all_repos if r.get("fork")]

    contrib = fetch_contributions()
    if contrib is None:
        contrib = extract_previous_contributions()

    since_year = (user.get("created_at") or "2022")[:4]
    metrics = {
        "own_repos": len(own_repos),
        "public_repos": len(all_repos),
        "fork_repos": len(fork_repos),
        "stars": sum(int(r.get("stargazers_count", 0)) for r in all_repos),
        "forks": sum(int(r.get("forks_count", 0)) for r in all_repos),
        "contributions": contrib,
        "since_year": since_year,
    }

    # Language breakdown by primary language of original public repos
    lang_counts: dict[str, int] = {}
    for r in own_repos:
        lang = r.get("language") or "Other"
        lang_counts[lang] = lang_counts.get(lang, 0) + 1
    total_lang = sum(lang_counts.values()) or 1
    sorted_langs = sorted(lang_counts.items(), key=lambda kv: (-kv[1], kv[0]))
    if len(sorted_langs) > 6:
        top = sorted_langs[:5]
        other_count = sum(c for _, c in sorted_langs[5:])
        top.append(("Other", other_count))
        sorted_langs = top
    languages = [(lang, count, count * 100.0 / total_lang) for lang, count in sorted_langs]

    today = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")

    dark_svg = render_stats_svg("dark", metrics, languages, today)
    light_svg = render_stats_svg("light", metrics, languages, today)

    changed = False
    changed |= write_if_changed(STATS_DARK_PATH, dark_svg, ignore_date=True)
    changed |= write_if_changed(STATS_LIGHT_PATH, light_svg, ignore_date=True)

    descriptions = {r["name"]: get_description(r) for r in own_repos}
    projects_md = render_projects_markdown(own_repos, descriptions)
    badges_md = render_top_badges(metrics)

    readme = README_PATH.read_text(encoding="utf-8")
    readme = replace_block(readme, BADGES_START, BADGES_END, badges_md)
    readme = replace_block(readme, PROJECTS_START, PROJECTS_END, projects_md)
    changed |= write_if_changed(README_PATH, readme, ignore_date=False)

    status = "updated" if changed else "unchanged"
    print(f"Profile {status}: own={metrics['own_repos']} public={metrics['public_repos']} stars={metrics['stars']} forks={metrics['forks']} contrib={metrics['contributions']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
