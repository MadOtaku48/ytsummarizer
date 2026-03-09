"""Stage 1-B: STT fallback for videos without subtitles."""

from __future__ import annotations

import logging
import subprocess
from pathlib import Path

from yts.models import SubtitleSegment

logger = logging.getLogger(__name__)


def extract_audio(video_path: Path, cache_dir: Path) -> Path:
    """Extract audio from video using ffmpeg."""
    audio_path = cache_dir / "audio.mp3"
    if audio_path.exists():
        logger.info("Using cached audio: %s", audio_path)
        return audio_path

    logger.info("Extracting audio from video...")
    subprocess.run(
        [
            "ffmpeg", "-i", str(video_path),
            "-vn", "-acodec", "libmp3lame", "-q:a", "2",
            "-y", str(audio_path),
        ],
        capture_output=True,
        check=True,
    )
    return audio_path


def transcribe_mlx(audio_path: Path) -> list[SubtitleSegment]:
    """Transcribe audio using mlx-whisper in a subprocess (Metal GPU isolation)."""
    import json as _json
    import sys
    import tempfile

    logger.info("Transcribing with mlx-whisper (subprocess, Apple Silicon GPU)...")

    # mlx-whisper를 별도 프로세스로 실행하여 Metal GPU 충돌 방지
    script = f"""
import json, sys
import mlx_whisper
result = mlx_whisper.transcribe(
    "{audio_path}",
    path_or_hf_repo="mlx-community/whisper-large-v3-turbo",
    word_timestamps=True,
)
segments = []
for seg in result.get("segments", []):
    segments.append({{"start": seg["start"], "end": seg["end"], "text": seg["text"].strip()}})
json.dump(segments, sys.stdout, ensure_ascii=False)
"""
    proc = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=3600,  # 1시간 타임아웃
    )
    if proc.returncode != 0:
        raise RuntimeError(f"mlx-whisper subprocess failed:\n{proc.stderr}")

    raw_segments = _json.loads(proc.stdout)
    segments: list[SubtitleSegment] = []
    for seg in raw_segments:
        segments.append(SubtitleSegment(
            start=seg["start"],
            end=seg["end"],
            text=seg["text"],
        ))

    logger.info("Transcribed %d segments", len(segments))
    return segments


def transcribe(
    video_path: Path,
    cache_dir: Path,
    engine: str = "auto",
) -> tuple[list[SubtitleSegment], str]:
    """Run STT on video. Returns (segments, engine_used)."""
    cache_dir.mkdir(parents=True, exist_ok=True)

    # Check for cached STT result
    stt_cache = cache_dir / "stt_segments.json"
    if stt_cache.exists():
        import json
        data = json.loads(stt_cache.read_text())
        segments = [SubtitleSegment.model_validate(s) for s in data["segments"]]
        logger.info("Using cached STT result (%d segments)", len(segments))
        return segments, data.get("engine", "cached")

    # Extract audio
    audio_path = extract_audio(video_path, cache_dir)

    # Choose engine
    if engine == "auto":
        engine = _detect_engine()

    if engine == "mlx":
        segments = transcribe_mlx(audio_path)
    else:
        raise RuntimeError(f"STT engine '{engine}' not supported yet. Use mlx on Apple Silicon.")

    # Cache result
    import json
    stt_cache.write_text(json.dumps({
        "engine": engine,
        "segments": [s.model_dump() for s in segments],
    }, ensure_ascii=False, indent=2))

    return segments, engine


def _detect_engine() -> str:
    """Detect best available STT engine."""
    import platform
    if platform.machine() == "arm64" and platform.system() == "Darwin":
        try:
            import mlx_whisper  # noqa: F401
            return "mlx"
        except ImportError:
            pass
    return "whisper"
