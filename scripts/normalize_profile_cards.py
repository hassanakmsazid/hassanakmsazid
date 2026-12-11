#!/usr/bin/env python3
"""Fetch the four profile cards and normalize their intrinsic SVG dimensions.

Each generated card uses a 480 x 260 SVG canvas. The original card artwork is
preserved and scaled to the common canvas so GitHub renders all four cards at
the same aspect ratio without HTML height overrides.
"""

from __future__ import annotations

import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
CARD_DIR = ROOT / "metrics" / "cards"
CARD_WIDTH = 480
CARD_HEIGHT = 260
USER_AGENT = "hassanakmsazid-profile-card-generator/1.0"

SOURCES = {
    "contributions.svg": (
        "https://github-stats-extended.vercel.app/api"
        "?username=hassanakmsazid"
        "&show_icons=true"
        "&include_all_commits=true"
        "&hide_rank=true"
        "&show=reviews,prs_merged,prs_merged_percentage"
        "&custom_title=GitHub%20Contributions"
        "&theme=dark"
        "&title_color=58A6FF"
        "&text_color=C9D1D9"
        "&icon_color=58A6FF"
        "&bg_color=0D1117"
        "&border_color=30363D"
        "&card_width=480"
        "&line_height=24"
        "&number_format=long"
        "&disable_animations=true"
    ),
    "languages.svg": (
        "https://github-profile-summary-cards.vercel.app/api/cards/repos-per-language"
        "?username=hassanakmsazid&theme=github_dark"
    ),
    "commit-activity.svg": (
        "https://github-readme-activity-graph.ashutosh-dwivedi0710.workers.dev/graph"
        "?username=hassanakmsazid"
        "&bg_color=0D1117"
        "&color=C9D1D9"
        "&title_color=58A6FF"
        "&line=58A6FF"
        "&point=58A6FF"
        "&area_color=1F6FEB"
        "&area=true"
        "&border_color=30363D"
        "&radius=4"
        "&height=600"
        "&days=31"
        "&grid=false"
        "&custom_title=Commit%20Activity%20-%20Last%2031%20Days"
    ),
}


def fetch_text(url: str) -> str:
    request = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "image/svg+xml,*/*"})
    with urlopen(request, timeout=45) as response:
        if response.status != 200:
            raise RuntimeError(f"Request failed ({response.status}) for {url}")
        data = response.read(5_000_000)
    return data.decode("utf-8-sig")


def normalize_svg(svg_text: str, source_name: str) -> str:
    try:
        root = ET.fromstring(svg_text)
    except ET.ParseError as exc:
        raise RuntimeError(f"{source_name} did not return valid SVG/XML: {exc}") from exc

    local_tag = root.tag.rsplit("}", 1)[-1].lower()
    if local_tag != "svg":
        raise RuntimeError(f"{source_name} returned an unexpected root element: {root.tag}")

    opening = re.search(r"<svg\\b[^>]*>", svg_text, flags=re.IGNORECASE | re.DOTALL)
    if not opening:
        raise RuntimeError(f"Could not locate the SVG root tag in {source_name}")

    tag = opening.group(0)

    def set_attribute(current_tag: str, name: str, value: str) -> str:
        pattern = re.compile(
            r"(?<![\\w:-])" + re.escape(name) + r"\\s*=\\s*([\\\"']).*?\\1",
            flags=re.DOTALL,
        )
        replacement = f'{name}="{value}"'
        if pattern.search(current_tag):
            return pattern.sub(replacement, current_tag, count=1)
        return current_tag[:-1] + f' {replacement}>'

    tag = set_attribute(tag, "width", str(CARD_WIDTH))
    tag = set_attribute(tag, "height", str(CARD_HEIGHT))
    tag = set_attribute(tag, "preserveAspectRatio", "none")

    normalized = svg_text[: opening.start()] + tag + svg_text[opening.end() :]
    # Parse again after editing to make sure the saved file remains valid SVG.
    ET.fromstring(normalized)
    return normalized


def main() -> int:
    CARD_DIR.mkdir(parents=True, exist_ok=True)

    # Fetch and validate every remote card before writing any output.
    generated: dict[str, str] = {}
    for filename, url in SOURCES.items():
        print(f"Fetching {filename}...")
        generated[filename] = normalize_svg(fetch_text(url), filename)

    streak_source = ROOT / "metrics" / "streak.svg"
    if not streak_source.is_file():
        raise RuntimeError("metrics/streak.svg is missing; the streak action must run first.")
    generated["streak.svg"] = normalize_svg(
        streak_source.read_text(encoding="utf-8"), "metrics/streak.svg"
    )

    for filename, content in generated.items():
        destination = CARD_DIR / filename
        destination.write_text(content, encoding="utf-8")
        print(f"Wrote {destination.relative_to(ROOT)} ({CARD_WIDTH}x{CARD_HEIGHT})")

    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        print(f"Profile card generation failed: {error}", file=sys.stderr)
        raise SystemExit(1)
