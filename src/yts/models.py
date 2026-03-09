"""Pydantic data models for the YTSummarizer pipeline."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, Field


class KeyPoint(BaseModel):
    text: str
    timestamp: int  # seconds


class Section(BaseModel):
    title: str
    start_time: int  # seconds
    end_time: int  # seconds
    summary: str
    key_points: list[KeyPoint] = Field(default_factory=list)
    capture_timestamps: list[int] = Field(default_factory=list)
    selected_image: str | None = None  # filename after selection
    caption: str | None = None  # image caption after vision selection


class StructuredSummary(BaseModel):
    tldr: str
    sections: list[Section]
    tags: list[str] = Field(default_factory=list)


class VideoMetadata(BaseModel):
    video_id: str
    title: str
    channel: str
    url: str
    duration: int  # seconds
    upload_date: str | None = None
    thumbnail_url: str | None = None


class SubtitleSegment(BaseModel):
    start: float  # seconds
    end: float  # seconds
    text: str


class PipelineResult(BaseModel):
    video_id: str
    metadata: VideoMetadata
    summary: StructuredSummary
    markdown_path: Path | None = None
    html_path: Path | None = None
    output_dir: Path | None = None
    text: str | None = None  # plain text for indexing


class ProcessingMetadata(BaseModel):
    video_id: str
    title: str
    channel: str
    url: str
    processed_at: str = Field(default_factory=lambda: datetime.now().isoformat())
    stt_engine: str | None = None
    sections_count: int = 0
    total_captures: int = 0
    model: str = "claude-sonnet-4-20250514"
    tags: list[str] = Field(default_factory=list)
