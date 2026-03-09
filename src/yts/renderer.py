"""Stage 5: Markdown and HTML generation using Jinja2 templates."""

from __future__ import annotations

import json
import logging
from pathlib import Path

from jinja2 import Environment, FileSystemLoader

from yts.models import ProcessingMetadata, StructuredSummary, VideoMetadata

logger = logging.getLogger(__name__)

TEMPLATES_DIR = Path(__file__).parent / "templates"


def _timestamp_filter(seconds: int) -> str:
    """Convert seconds to HH:MM:SS or MM:SS format."""
    h = seconds // 3600
    m = (seconds % 3600) // 60
    s = seconds % 60
    if h > 0:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def _format_upload_date(date_str: str | None) -> str:
    """Format YYYYMMDD to YYYY-MM-DD."""
    if not date_str or len(date_str) != 8:
        return "N/A"
    return f"{date_str[:4]}-{date_str[4:6]}-{date_str[6:]}"


def _build_env() -> Environment:
    env = Environment(loader=FileSystemLoader(str(TEMPLATES_DIR)), keep_trailing_newline=True)
    env.filters["timestamp"] = _timestamp_filter
    return env


def _render_template(
    template_name: str,
    metadata: VideoMetadata,
    summary: StructuredSummary,
    images: list[Path] | None = None,
    lang: str = "ko",
) -> str:
    env = _build_env()
    template = env.get_template(template_name)
    return template.render(
        metadata=metadata,
        summary=summary,
        upload_date=_format_upload_date(metadata.upload_date),
        duration=_timestamp_filter(metadata.duration),
        images=images,
        lang=lang,
    )


def render_markdown(
    metadata: VideoMetadata,
    summary: StructuredSummary,
    output_dir: Path,
    images: list[Path] | None = None,
) -> Path:
    """Render the summary markdown file."""
    output_dir.mkdir(parents=True, exist_ok=True)
    rendered = _render_template("summary.md.j2", metadata, summary, images)
    md_path = output_dir / "summary.md"
    md_path.write_text(rendered, encoding="utf-8")
    logger.info("Markdown written to %s", md_path)
    return md_path


def render_html(
    metadata: VideoMetadata,
    summary: StructuredSummary,
    output_dir: Path,
    images: list[Path] | None = None,
    lang: str = "ko",
) -> Path:
    """Render the summary HTML file."""
    output_dir.mkdir(parents=True, exist_ok=True)
    rendered = _render_template("summary.html.j2", metadata, summary, images, lang)
    html_path = output_dir / "summary.html"
    html_path.write_text(rendered, encoding="utf-8")
    logger.info("HTML written to %s", html_path)
    return html_path


def write_processing_metadata(
    metadata: VideoMetadata,
    summary: StructuredSummary,
    output_dir: Path,
    stt_engine: str | None = None,
    model: str = "claude-sonnet-4-20250514",
) -> Path:
    """Write processing metadata JSON."""
    proc_meta = ProcessingMetadata(
        video_id=metadata.video_id,
        title=metadata.title,
        channel=metadata.channel,
        url=metadata.url,
        stt_engine=stt_engine,
        sections_count=len(summary.sections),
        total_captures=sum(len(s.capture_timestamps) for s in summary.sections),
        model=model,
        tags=summary.tags,
    )

    meta_path = output_dir / "metadata.json"
    meta_path.write_text(
        json.dumps(proc_meta.model_dump(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    logger.info("Metadata written to %s", meta_path)
    return meta_path
