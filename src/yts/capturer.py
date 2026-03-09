"""Stage 3: Highlight frame extraction using ffmpeg."""

from __future__ import annotations

import logging
import subprocess
from pathlib import Path

from yts.models import StructuredSummary

logger = logging.getLogger(__name__)


def extract_frames(
    video_path: Path,
    summary: StructuredSummary,
    cache_dir: Path,
    max_candidates: int = 8,
) -> dict[int, list[Path]]:
    """Extract candidate frames for each section.

    Returns:
        dict mapping section index to list of captured frame paths.
    """
    captures_dir = cache_dir / "captures"
    captures_dir.mkdir(parents=True, exist_ok=True)

    section_frames: dict[int, list[Path]] = {}

    for idx, section in enumerate(summary.sections):
        timestamps = section.capture_timestamps[:max_candidates]
        if not timestamps:
            logger.warning("Section %d (%s) has no capture timestamps, skipping", idx, section.title)
            section_frames[idx] = []
            continue

        # Check cache
        existing = sorted(captures_dir.glob(f"section_{idx:02d}_*.jpg"))
        if existing:
            logger.info("Using %d cached frames for section %d", len(existing), idx)
            section_frames[idx] = existing
            continue

        frames: list[Path] = []
        for ts in timestamps:
            out_path = captures_dir / f"section_{idx:02d}_{ts}.jpg"
            try:
                subprocess.run(
                    [
                        "ffmpeg",
                        "-ss", str(ts),
                        "-i", str(video_path),
                        "-frames:v", "1",
                        "-q:v", "2",
                        "-y",
                        str(out_path),
                    ],
                    capture_output=True,
                    check=True,
                    timeout=30,
                )
                if out_path.exists() and out_path.stat().st_size > 0:
                    frames.append(out_path)
                else:
                    logger.warning("Empty frame at t=%ds, skipping", ts)
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
                logger.warning("Failed to extract frame at t=%ds: %s", ts, e)

        logger.info("Extracted %d/%d frames for section %d (%s)",
                     len(frames), len(timestamps), idx, section.title)
        section_frames[idx] = frames

    return section_frames


def filter_blurry_frames(
    frames: list[Path],
    threshold: int = 100,
) -> list[Path]:
    """Filter out blurry frames using Laplacian variance (optional, requires opencv)."""
    if threshold <= 0:
        return frames

    try:
        import cv2
        import numpy as np
    except ImportError:
        logger.debug("OpenCV not available, skipping blur filter")
        return frames

    filtered = []
    for frame_path in frames:
        img = cv2.imread(str(frame_path), cv2.IMREAD_GRAYSCALE)
        if img is None:
            continue
        variance = cv2.Laplacian(img, cv2.CV_64F).var()
        if variance >= threshold:
            filtered.append(frame_path)
        else:
            logger.debug("Filtered blurry frame %s (variance=%.1f)", frame_path.name, variance)

    if not filtered and frames:
        # Don't filter all frames — keep the best one
        logger.debug("All frames below threshold, keeping best one")
        return frames[:1]

    return filtered
