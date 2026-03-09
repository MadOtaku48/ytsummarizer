"""Main pipeline orchestration."""

from __future__ import annotations

import hashlib
import logging
import time
from pathlib import Path
from typing import Callable

from yts.capturer import extract_frames, filter_blurry_frames
from yts.config import YTSConfig
from yts.downloader import (
    download_metadata,
    download_subtitles,
    download_video,
    extract_video_id,
    format_subtitle_for_llm,
    parse_vtt,
)
from yts.models import PipelineResult, VideoMetadata
from yts.renderer import render_html, render_markdown, write_processing_metadata
from yts.selector import convert_to_webp, select_images
from yts.stt import transcribe
from yts.summarizer import summarize

logger = logging.getLogger(__name__)

LONG_VIDEO_THRESHOLD = 3 * 3600


def _is_url(source: str) -> bool:
    return source.startswith("http://") or source.startswith("https://")


def _local_video_id(path: str) -> str:
    """Generate a short ID from a local file path."""
    name = Path(path).stem
    h = hashlib.md5(path.encode()).hexdigest()[:6]
    # Sanitize: keep alphanumeric, hyphens, underscores
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in name)
    return f"{safe}_{h}"


class YTSPipeline:
    def __init__(
        self,
        config: YTSConfig | None = None,
        on_progress: Callable[[str, str], None] | None = None,
    ):
        self.config = config or YTSConfig()
        self.on_progress = on_progress or (lambda stage, msg: None)

    def _progress(self, stage: str, msg: str) -> None:
        logger.info("[%s] %s", stage, msg)
        self.on_progress(stage, msg)

    def run(
        self,
        source: str,
        output_dir: Path | None = None,
        lang: str | None = None,
        style: str | None = None,
        no_images: bool = False,
        force: bool = False,
    ) -> PipelineResult:
        start_time = time.time()
        lang = lang or self.config.general.default_lang
        style = style or self.config.general.style

        if _is_url(source):
            return self._run_youtube(source, output_dir, lang, style, no_images, force, start_time)
        else:
            return self._run_local(source, output_dir, lang, style, no_images, force, start_time)

    def _run_youtube(
        self, url, output_dir, lang, style, no_images, force, start_time,
    ) -> PipelineResult:
        video_id = extract_video_id(url)
        base_output = output_dir or self.config.output_dir
        video_output = base_output / video_id
        cache_dir = video_output / ".cache"

        if force:
            import shutil
            if cache_dir.exists():
                shutil.rmtree(cache_dir)

        # Stage 1: Metadata
        self._progress("stage1", "Downloading metadata...")
        try:
            metadata = download_metadata(url, cache_dir)
        except Exception as e:
            err_msg = str(e)
            if "Private video" in err_msg or "Sign in" in err_msg:
                raise RuntimeError(
                    "This video is private or age-restricted. "
                    "Try setting yt-dlp cookies: yt-dlp --cookies-from-browser chrome"
                ) from e
            raise
        self._progress("stage1", f"Video: {metadata.title} ({metadata.duration}s)")

        if metadata.duration > LONG_VIDEO_THRESHOLD:
            hours = metadata.duration / 3600
            self._progress("warning", f"Long video ({hours:.1f}h). API costs may be higher than usual.")

        # Stage 1: Subtitles
        self._progress("stage1", "Downloading subtitles...")
        sub_path, sub_source = download_subtitles(url, cache_dir)

        stt_engine = None
        if sub_path is None:
            self._progress("stage1b", "No subtitles found. Running STT fallback...")
            video_path_for_stt = download_video(url, cache_dir, max_resolution=self.config.video.max_resolution)
            segments, stt_engine = transcribe(video_path_for_stt, cache_dir, engine=self.config.stt.engine)
            subtitle_text = format_subtitle_for_llm(segments)
            self._progress("stage1b", f"STT complete: {len(segments)} segments ({stt_engine})")
        else:
            self._progress("stage1", f"Parsing subtitles ({sub_source})...")
            segments = parse_vtt(sub_path)
            subtitle_text = format_subtitle_for_llm(segments)
            self._progress("stage1", f"Parsed {len(segments)} subtitle segments")

        # Stage 2-5
        return self._run_stages_2_to_5(
            metadata=metadata,
            subtitle_text=subtitle_text,
            video_source=url,
            cache_dir=cache_dir,
            video_output=video_output,
            lang=lang,
            style=style,
            no_images=no_images,
            stt_engine=stt_engine,
            start_time=start_time,
        )

    def _run_local(
        self, file_path, output_dir, lang, style, no_images, force, start_time,
    ) -> PipelineResult:
        import subprocess

        path = Path(file_path).resolve()
        if not path.exists():
            raise FileNotFoundError(f"Video file not found: {path}")

        video_id = _local_video_id(file_path)
        base_output = output_dir or self.config.output_dir
        video_output = base_output / video_id
        cache_dir = video_output / ".cache"
        cache_dir.mkdir(parents=True, exist_ok=True)

        if force:
            import shutil
            if cache_dir.exists():
                shutil.rmtree(cache_dir)
                cache_dir.mkdir(parents=True, exist_ok=True)

        # Get duration via ffprobe
        self._progress("stage1", f"Local video: {path.name}")
        try:
            probe = subprocess.run(
                ["ffprobe", "-v", "quiet", "-show_entries", "format=duration",
                 "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
                capture_output=True, text=True, check=True,
            )
            duration = int(float(probe.stdout.strip()))
        except Exception:
            duration = 0

        metadata = VideoMetadata(
            video_id=video_id,
            title=path.stem,
            channel="Local",
            url=f"file://{path}",
            duration=duration,
        )

        # Symlink video to cache for frame capture
        cached_video = cache_dir / "video.mp4"
        if not cached_video.exists():
            cached_video.symlink_to(path)

        # STT (local files have no subtitles)
        self._progress("stage1b", "Running STT on local video...")
        segments, stt_engine = transcribe(path, cache_dir, engine=self.config.stt.engine)
        subtitle_text = format_subtitle_for_llm(segments)
        self._progress("stage1b", f"STT complete: {len(segments)} segments ({stt_engine})")

        return self._run_stages_2_to_5(
            metadata=metadata,
            subtitle_text=subtitle_text,
            video_source=None,
            cache_dir=cache_dir,
            video_output=video_output,
            lang=lang,
            style=style,
            no_images=no_images,
            stt_engine=stt_engine,
            start_time=start_time,
        )

    def _run_stages_2_to_5(
        self, *, metadata, subtitle_text, video_source,
        cache_dir, video_output, lang, style,
        no_images, stt_engine, start_time,
    ) -> PipelineResult:
        # Stage 2: Summarize
        self._progress("stage2", "Generating structured summary via Claude API...")
        summary = self._retry(
            lambda: summarize(subtitle_text, config=self.config, cache_dir=cache_dir, lang=lang, style=style),
            stage="stage2",
        )
        self._progress("stage2", f"Generated {len(summary.sections)} sections")

        # Stage 3 & 4: Images
        images = None
        if not no_images:
            try:
                video_path = cache_dir / "video.mp4"
                if video_path.exists() or (video_path.is_symlink()):
                    images = self._process_images_from_video(video_path, summary, cache_dir, video_output, lang)
                elif video_source:
                    images = self._process_images(video_source, summary, cache_dir, video_output, lang)
            except Exception as e:
                self._progress("warning", f"Image processing failed, continuing without images: {e}")
                logger.exception("Image processing error")

        # Stage 5: Render
        self._progress("stage5", "Rendering markdown + HTML...")
        md_path = render_markdown(metadata, summary, video_output, images=images)
        html_path = render_html(metadata, summary, video_output, images=images, lang=lang)
        write_processing_metadata(metadata, summary, video_output, stt_engine=stt_engine, model=self.config.model)

        plain_text = f"{metadata.title}\n\n{summary.tldr}\n\n"
        for section in summary.sections:
            plain_text += f"## {section.title}\n{section.summary}\n\n"

        elapsed = time.time() - start_time
        self._progress("done", f"Output saved to {video_output}/ ({elapsed:.0f}s)")

        return PipelineResult(
            video_id=metadata.video_id,
            metadata=metadata,
            summary=summary,
            markdown_path=md_path,
            html_path=html_path,
            output_dir=video_output,
            text=plain_text,
        )

    def _process_images(self, url, summary, cache_dir, video_output, lang):
        """Download video and process images."""
        self._progress("stage3", "Downloading video for frame capture...")
        video_path = download_video(url, cache_dir, max_resolution=self.config.video.max_resolution)
        return self._process_images_from_video(video_path, summary, cache_dir, video_output, lang)

    def _process_images_from_video(self, video_path, summary, cache_dir, video_output, lang):
        """Extract frames and select images from a video file."""
        self._progress("stage3", "Extracting candidate frames...")
        section_frames = extract_frames(
            video_path, summary, cache_dir,
            max_candidates=self.config.capture.max_candidates_per_section,
        )

        blur_threshold = self.config.capture.blur_threshold
        if blur_threshold > 0:
            for idx in section_frames:
                section_frames[idx] = filter_blurry_frames(section_frames[idx], threshold=blur_threshold)

        total_frames = sum(len(f) for f in section_frames.values())
        self._progress("stage3", f"Extracted {total_frames} candidate frames")

        self._progress("stage4", "Selecting best images via Claude Vision...")
        selections = self._retry(
            lambda: select_images(section_frames, summary, self.config, cache_dir, lang=lang),
            stage="stage4",
        )

        images_dir = video_output / "images"
        images_dir.mkdir(parents=True, exist_ok=True)
        images = []

        for idx, section in enumerate(summary.sections):
            if idx in selections:
                src_path, caption = selections[idx]
                dst_name = f"section_{idx + 1:02d}.webp"
                dst_path = images_dir / dst_name
                convert_to_webp(src_path, dst_path, quality=self.config.capture.image_quality, max_width=self.config.capture.max_width)
                section.selected_image = dst_name
                section.caption = caption
                images.append(dst_path)
            else:
                images.append(None)

        self._progress("stage4", f"Selected and converted {len(selections)} images")
        return images

    def _retry(self, fn, stage: str, max_retries: int = 3):
        """Retry with exponential backoff for API calls."""
        import anthropic

        for attempt in range(max_retries):
            try:
                return fn()
            except (anthropic.RateLimitError, anthropic.APIStatusError) as e:
                if attempt == max_retries - 1:
                    raise
                wait = 2 ** (attempt + 1)
                self._progress(stage, f"API error, retrying in {wait}s... ({e})")
                time.sleep(wait)
            except Exception:
                raise
