#!/usr/bin/env python3
"""Fetch the four profile cards and normalize their intrinsic SVG dimensions.

The provider artwork and data are retained, but each output SVG receives the
same 480 x 260 intrinsic canvas. This changes the image files themselves,
not the README's HTML display boxes.
"""

from __future__ import annotations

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
    request = Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": "image/svg+xml,*/*"},
    )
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
        raise RuntimeError(
            f"{source_name} returned an unexpected root element: {root.tag}"
        )

    # The activity graph contains nested SVG and XHTML foreignObject markup.
    # Preserve its provider-generated inner XML byte-for-byte: reserializing
    # it with ElementTree changes namespace prefixes and can break rendering.
    if source_name == "commit-activity.svg":
        import re

        match = re.search(r"<svg\b[^>]*>", svg_text, flags=re.IGNORECASE | re.DOTALL)
        if not match:
            raise RuntimeError("Could not locate commit graph SVG root element.")

        root_tag = match.group(0)

        def replace_attribute(tag: str, name: str, value: str) -> str:
            pattern = re.compile(
                r"(?<![\w:-])" + re.escape(name) + r"\s*=\s*([\"']).*?\1",
                flags=re.DOTALL,
            )
            replacement = f'{name}="{value}"'
            if pattern.search(tag):
                return pattern.sub(replacement, tag, count=1)
            return tag[:-1] + f' {replacement}>'

        root_tag = replace_attribute(root_tag, "width", str(CARD_WIDTH))
        root_tag = replace_attribute(root_tag, "height", str(CARD_HEIGHT))
        # Keep the provider's original viewBox and default aspect-ratio
        # behavior so the entire graph, labels, and title remain visible.
        root_tag = re.sub(
            r'\s+preserveAspectRatio\s*=\s*([\"']).*?\1',
            "",
            root_tag,
            count=1,
            flags=re.DOTALL,
        )
        normalized = svg_text[:match.start()] + root_tag + svg_text[match.end():]
        ET.fromstring(normalized)
        return normalized if normalized.endswith("\n") else normalized + "\n"

    # Other cards are simple SVGs and can safely be serialized with a common
    # intrinsic canvas while preserving their original viewBox.
    ET.register_namespace("", "http://www.w3.org/2000/svg")
    ET.register_namespace("xlink", "http://www.w3.org/1999/xlink")
    root.set("width", str(CARD_WIDTH))
    root.set("height", str(CARD_HEIGHT))
    if "viewBox" not in root.attrib:
        width = root.attrib.get("width", str(CARD_WIDTH)).replace("px", "")
        height = root.attrib.get("height", str(CARD_HEIGHT)).replace("px", "")
        root.set("viewBox", f"0 0 {width} {height}")
    root.set("preserveAspectRatio", "none")

    normalized = ET.tostring(root, encoding="unicode")
    ET.fromstring(normalized)
    return normalized + "\n"


def main() -> int:
    CARD_DIR.mkdir(parents=True, exist_ok=True)

    # Fetch and validate every remote card before writing any output.
    generated: dict[str, str] = {}
    for filename, url in SOURCES.items():
        print(f"Fetching {filename}...")
        generated[filename] = normalize_svg(fetch_text(url), filename)

    streak_source = ROOT / "metrics" / "streak.svg"
    if not streak_source.is_file():
        raise RuntimeError(
            "metrics/streak.svg is missing; the streak action must run first."
        )
    generated["streak.svg"] = normalize_svg(
        streak_source.read_text(encoding="utf-8"), "metrics/streak.svg"
    )

    for filename, content in generated.items():
        destination = CARD_DIR / filename
        destination.write_text(content, encoding="utf-8")
        print(
            f"Wrote {destination.relative_to(ROOT)} "
            f"({CARD_WIDTH}x{CARD_HEIGHT})"
        )

    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        print(f"Profile card generation failed: {error}", file=sys.stderr)
        raise SystemExit(1)
