"""Stage 1: Video metadata and subtitle extraction using yt-dlp."""

from __future__ import annotations

import json
import logging
import re
import subprocess
from pathlib import Path

from yts.models import SubtitleSegment, VideoMetadata

logger = logging.getLogger(__name__)


def extract_video_id(url: str) -> str:
    """Extract VIDEO_ID from various YouTube URL formats."""
    patterns = [
        r"(?:v=|/v/|youtu\.be/)([a-zA-Z0-9_-]{11})",
        r"(?:shorts/)([a-zA-Z0-9_-]{11})",
    ]
    for pattern in patterns:
        match = re.search(pattern, url)
        if match:
            return match.group(1)
    raise ValueError(f"Could not extract video ID from URL: {url}")


def download_metadata(url: str, cache_dir: Path) -> VideoMetadata:
    """Download video metadata using yt-dlp."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    meta_path = cache_dir / "metadata.json"

    if meta_path.exists():
        logger.info("Using cached metadata")
        data = json.loads(meta_path.read_text())
        return _parse_metadata(data, url)

    result = subprocess.run(
        ["yt-dlp", "--dump-json", "--no-download", url],
        capture_output=True,
        text=True,
        check=True,
    )
    data = json.loads(result.stdout)
    meta_path.write_text(json.dumps(data, ensure_ascii=False, indent=2))
    return _parse_metadata(data, url)


def _parse_metadata(data: dict, url: str) -> VideoMetadata:
    return VideoMetadata(
        video_id=data["id"],
        title=data.get("title", "Unknown"),
        channel=data.get("channel", data.get("uploader", "Unknown")),
        url=url,
        duration=data.get("duration", 0),
        upload_date=data.get("upload_date"),
        thumbnail_url=data.get("thumbnail"),
    )


def download_subtitles(url: str, cache_dir: Path) -> tuple[Path | None, str | None]:
    """Download subtitles. Returns (subtitle_path, subtitle_source) or (None, None)."""
    cache_dir.mkdir(parents=True, exist_ok=True)

    # Check for cached subtitles
    for ext in ("vtt", "srt"):
        cached = cache_dir / f"subtitle.{ext}"
        if cached.exists():
            logger.info("Using cached subtitles: %s", cached)
            return cached, "cached"

    # Try manual subtitles first, then auto-generated
    for sub_type, label in [("", "manual"), ("--write-auto-subs", "auto")]:
        args = [
            "yt-dlp",
            "--write-subs" if not sub_type else sub_type,
            "--sub-format", "vtt",
            "--skip-download",
            "--sub-langs", "en,ko,ja,zh,.*",
            "-o", str(cache_dir / "subtitle"),
            url,
        ]
        if sub_type:
            args.insert(1, sub_type)
            # Remove duplicate --write-subs if present
            args = [a for a in args if a != "--write-subs"]

        result = subprocess.run(args, capture_output=True, text=True)

        # Find downloaded subtitle file
        for f in cache_dir.glob("subtitle*.vtt"):
            # Rename to clean name
            clean_path = cache_dir / "subtitle.vtt"
            f.rename(clean_path)
            logger.info("Downloaded %s subtitles: %s", label, clean_path)
            return clean_path, label

        for f in cache_dir.glob("subtitle*.srt"):
            clean_path = cache_dir / "subtitle.srt"
            f.rename(clean_path)
            logger.info("Downloaded %s subtitles: %s", label, clean_path)
            return clean_path, label

    logger.warning("No subtitles available for this video")
    return None, None


def download_video(url: str, cache_dir: Path, max_resolution: int = 720) -> Path:
    """Download video file for frame capture."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    video_path = cache_dir / "video.mp4"

    if video_path.exists():
        logger.info("Using cached video: %s", video_path)
        return video_path

    subprocess.run(
        [
            "yt-dlp",
            "-f", f"bestvideo[height<={max_resolution}]+bestaudio/best[height<={max_resolution}]",
            "--merge-output-format", "mp4",
            "-o", str(video_path),
            url,
        ],
        check=True,
    )
    return video_path


def parse_vtt(path: Path) -> list[SubtitleSegment]:
    """Parse VTT/SRT subtitle file into segments."""
    content = path.read_text(encoding="utf-8")
    segments: list[SubtitleSegment] = []

    # Pattern for VTT/SRT timestamps: 00:01:23.456 --> 00:01:25.789
    pattern = re.compile(
        r"(\d{1,2}:?\d{2}:\d{2}[.,]\d{3})\s*-->\s*(\d{1,2}:?\d{2}:\d{2}[.,]\d{3})"
    )

    lines = content.split("\n")
    i = 0
    while i < len(lines):
        match = pattern.search(lines[i])
        if match:
            start = _timestamp_to_seconds(match.group(1))
            end = _timestamp_to_seconds(match.group(2))
            i += 1
            text_lines = []
            while i < len(lines) and lines[i].strip():
                # Strip VTT formatting tags
                line = re.sub(r"<[^>]+>", "", lines[i].strip())
                if line:
                    text_lines.append(line)
                i += 1
            text = " ".join(text_lines)
            if text:
                segments.append(SubtitleSegment(start=start, end=end, text=text))
        else:
            i += 1

    # Deduplicate consecutive identical text
    deduped: list[SubtitleSegment] = []
    for seg in segments:
        if not deduped or seg.text != deduped[-1].text:
            deduped.append(seg)
        else:
            deduped[-1].end = seg.end

    return deduped


def _timestamp_to_seconds(ts: str) -> float:
    """Convert HH:MM:SS.mmm or MM:SS.mmm to seconds."""
    ts = ts.replace(",", ".")
    parts = ts.split(":")
    if len(parts) == 3:
        h, m, s = parts
        return int(h) * 3600 + int(m) * 60 + float(s)
    elif len(parts) == 2:
        m, s = parts
        return int(m) * 60 + float(s)
    return float(ts)


def format_subtitle_for_llm(segments: list[SubtitleSegment]) -> str:
    """Format subtitle segments into text with timestamps for LLM input."""
    lines = []
    for seg in segments:
        ts = _seconds_to_timestamp(seg.start)
        lines.append(f"[{ts}] {seg.text}")
    return "\n".join(lines)


def _seconds_to_timestamp(seconds: float) -> str:
    """Convert seconds to HH:MM:SS format."""
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = int(seconds % 60)
    if h > 0:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"
