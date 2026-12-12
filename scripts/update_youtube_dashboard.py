#!/usr/bin/env python3
"""Generate the Cyanide AI video dashboard in the profile README.

Shorts are identified through the owner's curated public Shorts playlist.
Every public upload not present in that playlist is treated as long-form.
The full uploads playlist is scanned so the most-viewed lists are all-time
rankings across the channel's available public uploads.
"""

from __future__ import annotations

import html
import json
import os
import sys
import time
from datetime import datetime
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

ROOT_README = "README.md"
API_ROOT = "https://youtube.googleapis.com/youtube/v3"
CHANNEL_HANDLE = "@CyanideAI"
SHORTS_PLAYLIST_ID = "PLYQnsZCggLaQ"
MAX_PLAYLIST_ITEMS = 20_000
PAGE_SIZE = 50
TIMEZONE = ZoneInfo("Asia/Dhaka")

START_MARKER = "<!-- YOUTUBE_DASHBOARD_CONTENT:START -->"
END_MARKER = "<!-- YOUTUBE_DASHBOARD_CONTENT:END -->"


def api_get(resource: str, params: dict[str, str]) -> dict[str, Any]:
    api_key = os.environ.get("YOUTUBE_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError(
            "YOUTUBE_API_KEY is missing. Add it under repository "
            "Settings > Secrets and variables > Actions."
        )

    query = urlencode({**params, "key": api_key})
    request = Request(
        f"{API_ROOT}/{resource}?{query}",
        headers={
            "Accept": "application/json",
            "User-Agent": "CyanideAI-GitHub-Video-Dashboard/1.0",
        },
    )

    for attempt in range(4):
        try:
            with urlopen(request, timeout=35) as response:
                return json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            try:
                payload = json.loads(exc.read().decode("utf-8"))
            except (json.JSONDecodeError, UnicodeDecodeError):
                payload = {}
            error = payload.get("error", {})
            message = error.get("message") or exc.reason or "Unknown API error"
            errors = error.get("errors", [])
            reason = errors[0].get("reason", "") if errors else ""
            if exc.code in (429, 500, 502, 503, 504) and attempt < 3:
                time.sleep(2 ** attempt)
                continue
            suffix = f" (reason: {reason})" if reason else ""
            raise RuntimeError(
                f"YouTube API request failed with HTTP {exc.code}: "
                f"{message}{suffix}"
            ) from None
        except (URLError, TimeoutError) as exc:
            if attempt < 3:
                time.sleep(2 ** attempt)
                continue
            raise RuntimeError(
                f"Could not reach the YouTube Data API: {exc.reason if isinstance(exc, URLError) else exc}"
            ) from None

    raise RuntimeError("YouTube API request failed after retries.")


def resolve_channel() -> tuple[str, str, str]:
    payload = api_get(
        "channels",
        {
            "part": "id,snippet,contentDetails",
            "forHandle": CHANNEL_HANDLE,
            "maxResults": "1",
        },
    )
    items = payload.get("items", [])
    if not items:
        raise RuntimeError(
            f"No public YouTube channel was found for {CHANNEL_HANDLE}."
        )

    channel = items[0]
    channel_id = channel.get("id", "")
    channel_title = channel.get("snippet", {}).get("title", "Cyanide AI")
    uploads_id = (
        channel.get("contentDetails", {})
        .get("relatedPlaylists", {})
        .get("uploads", "")
    )
    if not channel_id or not uploads_id:
        raise RuntimeError("The channel response did not include its uploads playlist.")
    return channel_id, channel_title, uploads_id


def list_playlist_video_ids(playlist_id: str, description: str) -> list[str]:
    video_ids: list[str] = []
    seen: set[str] = set()
    page_token = ""

    while True:
        params = {
            "part": "snippet,contentDetails,status",
            "playlistId": playlist_id,
            "maxResults": str(PAGE_SIZE),
        }
        if page_token:
            params["pageToken"] = page_token

        payload = api_get("playlistItems", params)
        for item in payload.get("items", []):
            video_id = (
                item.get("contentDetails", {}).get("videoId")
                or item.get("snippet", {}).get("resourceId", {}).get("videoId")
            )
            if video_id and video_id not in seen:
                seen.add(video_id)
                video_ids.append(video_id)

        if len(video_ids) > MAX_PLAYLIST_ITEMS:
            raise RuntimeError(
                f"The {description} playlist exceeds the safety limit of "
                f"{MAX_PLAYLIST_ITEMS:,} videos."
            )

        page_token = payload.get("nextPageToken", "")
        if not page_token:
            break

    return video_ids


def get_video_details(video_ids: list[str]) -> dict[str, dict[str, Any]]:
    videos: dict[str, dict[str, Any]] = {}
    unique_ids = list(dict.fromkeys(video_ids))

    for offset in range(0, len(unique_ids), PAGE_SIZE):
        batch = unique_ids[offset : offset + PAGE_SIZE]
        payload = api_get(
            "videos",
            {
                "part": "snippet,statistics,contentDetails,status",
                "id": ",".join(batch),
                "maxResults": str(PAGE_SIZE),
            },
        )
        for video in payload.get("items", []):
            video_id = video.get("id")
            if video_id:
                videos[video_id] = video

    return videos


def is_public_video(video: dict[str, Any], channel_id: str) -> bool:
    snippet = video.get("snippet", {})
    status = video.get("status", {})
    return (
        snippet.get("channelId") == channel_id
        and status.get("privacyStatus", "public") == "public"
    )


def published_at(video: dict[str, Any]) -> str:
    value = video.get("snippet", {}).get("publishedAt", "")
    if not value:
        return ""
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed.astimezone(TIMEZONE).strftime("%d %b %Y")
    except ValueError:
        return value[:10]


def view_count(video: dict[str, Any]) -> int:
    try:
        return int(video.get("statistics", {}).get("viewCount", "0"))
    except (TypeError, ValueError):
        return 0


def thumbnail_url(video: dict[str, Any]) -> str:
    thumbnails = video.get("snippet", {}).get("thumbnails", {})
    for key in ("maxres", "standard", "high", "medium", "default"):
        item = thumbnails.get(key)
        if item and item.get("url"):
            return item["url"]
    video_id = video.get("id", "")
    return f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"


def format_views(count: int) -> str:
    return f"{count:,} views"


def render_video_card(video: dict[str, Any] | None, width: str) -> str:
    if not video:
        return (
            f'<td width="{width}" align="center" valign="middle">'
            '<sub>LOADING</sub></td>'
        )

    video_id = video["id"]
    title = html.escape(video.get("snippet", {}).get("title", "Untitled video"), quote=True)
    href = f"https://www.youtube.com/watch?v={video_id}"
    image = html.escape(thumbnail_url(video), quote=True)
    views = format_views(view_count(video))
    date = published_at(video)
    metadata = f"{views} &bull; {date}" if date else views

    return (
        f'<td width="{width}" align="center" valign="top">'
        f'<a href="{href}"><img src="{image}" width="100%" alt="{title}" /></a>'
        f'<br /><strong><a href="{href}">{title}</a></strong>'
        f'<br /><sub>{metadata}</sub>'
        "</td>"
    )


def render_video_table(
    videos: list[dict[str, Any]],
    title: str,
    cell_width: str = "280",
) -> str:
    # GitHub strips inline CSS from README HTML. Fixed pixel widths on the
    # cells provide real intrinsic width even when every slot is empty.
    cells = [
        render_video_card(videos[index] if index < len(videos) else None, cell_width)
        for index in range(3)
    ]
    return (
        '<table width="100%" border="1" cellpadding="10" cellspacing="0">'
        "<tbody>"
        f'<tr><th colspan="3" align="left">{html.escape(title)}</th></tr>'
        "<tr>"
        + "".join(cells)
        + "</tr></tbody></table>"
    )


def render_dashboard(
    latest_longform: list[dict[str, Any]],
    top_longform: list[dict[str, Any]],
    latest_shorts: list[dict[str, Any]],
    top_shorts: list[dict[str, Any]],
) -> str:
    shorts_row = (
        # Keep the two panels at half of the full 840px dashboard width.
        # No outer cell padding: the nested tables provide their own spacing.
        '<table width="100%" border="1" cellpadding="0" cellspacing="0">'
        "<tbody><tr>"
        '<td width="420" valign="top">'
        f'{render_video_table(latest_shorts, "LATEST SHORTS:", "120")}'
        "</td>"
        '<td width="420" valign="top">'
        f'{render_video_table(top_shorts, "MOST VIEWED SHORTS:", "120")}'
        "</td>"
        "</tr></tbody></table>"
    )

    return "\n\n".join(
        [
            render_video_table(latest_longform, "LATEST LONG-FORM VIDEOS:"),
            render_video_table(top_longform, "MOST VIEWED LONG-FORM VIDEOS:"),
            shorts_row,
            '<p align="right"><sub>Automatically refreshed daily from YouTube public data.</sub></p>',
        ]
    )

def update_readme(generated_html: str) -> None:
    readme = os.path.join(os.path.dirname(__file__), "..", ROOT_README)
    readme = os.path.abspath(readme)
    with open(readme, "r", encoding="utf-8") as file:
        content = file.read()

    if START_MARKER not in content or END_MARKER not in content:
        raise RuntimeError(
            "README dashboard markers are missing. Restore the "
            "YOUTUBE_DASHBOARD_CONTENT markers before running this script."
        )

    start = content.index(START_MARKER) + len(START_MARKER)
    end = content.index(END_MARKER)
    if end < start:
        raise RuntimeError("README dashboard markers are in the wrong order.")

    updated = content[:start] + "\n" + generated_html + "\n" + content[end:]
    if updated != content:
        with open(readme, "w", encoding="utf-8") as file:
            file.write(updated)
        print("Updated the YouTube dashboard in README.md.")
    else:
        print("The YouTube dashboard is already up to date.")


def main() -> int:
    channel_id, channel_title, uploads_playlist_id = resolve_channel()
    print(f"Resolved channel: {channel_title} ({channel_id})")

    print(f"Reading channel uploads playlist: {uploads_playlist_id}", flush=True)
    try:
        upload_ids = list_playlist_video_ids(uploads_playlist_id, "uploads")
    except RuntimeError as error:
        message = str(error).lower()
        is_playlist_not_found = (
            "playlistnotfound" in message
            or ("playlist" in message and "cannot be found" in message)
            or ("playlist" in message and "not found" in message)
        )
        if not is_playlist_not_found:
            raise
        print(
            "WARNING: The channel uploads playlist is not currently accessible. "
            "The long-form panels will remain empty until public uploads are "
            "available.",
            flush=True,
        )
        upload_ids = []
    print(f"Uploads playlist returned {len(upload_ids)} videos.", flush=True)

    print(f"Reading Shorts playlist: {SHORTS_PLAYLIST_ID}", flush=True)
    try:
        shorts_ids = list_playlist_video_ids(SHORTS_PLAYLIST_ID, "Shorts")
    except RuntimeError as error:
        message = str(error).lower()
        is_playlist_not_found = (
            "playlistnotfound" in message
            or ("playlist" in message and "cannot be found" in message)
            or ("playlist" in message and "not found" in message)
        )
        if not is_playlist_not_found:
            raise
        print(
            "WARNING: The Shorts playlist is not currently accessible to the "
            "YouTube API. Long-form sections will still update; Shorts panels "
            "will stay empty until the playlist is public/unlisted and its ID "
            "is confirmed.",
            flush=True,
        )
        shorts_ids = []
    print(f"Shorts playlist returned {len(shorts_ids)} videos.", flush=True)

    if not upload_ids:
        print(
            "The channel currently has no retrievable public uploads. "
            "The long-form panels will remain empty until videos are published."
        )
    if not shorts_ids:
        print(
            "Shorts playlist currently has no videos. "
            "The Shorts panels will remain empty until videos are added."
        )

    print(
        f"Found {len(upload_ids)} upload entries and "
        f"{len(shorts_ids)} Shorts playlist entries."
    )
    videos = get_video_details(list(dict.fromkeys(upload_ids + shorts_ids)))

    public_uploads = [
        videos[video_id]
        for video_id in upload_ids
        if video_id in videos and is_public_video(videos[video_id], channel_id)
    ]
    public_shorts = [
        videos[video_id]
        for video_id in shorts_ids
        if video_id in videos and is_public_video(videos[video_id], channel_id)
    ]
    shorts_set = {video["id"] for video in public_shorts}
    longform = [
        video for video in public_uploads if video["id"] not in shorts_set
    ]

    latest_longform = sorted(
        longform,
        key=lambda item: item.get("snippet", {}).get("publishedAt", ""),
        reverse=True,
    )[:3]
    top_longform = sorted(
        longform, key=view_count, reverse=True
    )[:3]
    latest_shorts = sorted(
        public_shorts,
        key=lambda item: item.get("snippet", {}).get("publishedAt", ""),
        reverse=True,
    )[:3]
    top_shorts = sorted(public_shorts, key=view_count, reverse=True)[:3]

    print(
        f"Dashboard selection: {len(longform)} long-form videos, "
        f"{len(public_shorts)} Shorts."
    )
    update_readme(
        render_dashboard(
            latest_longform,
            top_longform,
            latest_shorts,
            top_shorts,
        )
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        print(f"YouTube dashboard generation failed: {error}", file=sys.stderr)
        raise SystemExit(1)
