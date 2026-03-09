"""Stage 4: Vision-based image selection using Claude Vision API."""

from __future__ import annotations

import base64
import json
import logging
from pathlib import Path

import anthropic
from PIL import Image

from yts.config import YTSConfig
from yts.models import StructuredSummary

logger = logging.getLogger(__name__)

SELECTION_PROMPT = """You are selecting the best representative image for each section of a video summary.

For each section, I'll provide:
- The section title and summary
- Multiple candidate frame captures from that section

For each section, select the ONE best image and write a concise caption for it.

Selection criteria (in priority order):
1. Still-frame quality: The image must look good as a standalone still photo. REJECT any frame that looks like a mid-motion blur, mid-transition, has ghosting, interlacing artifacts, or awkward facial expressions (mouth wide open, eyes half-closed, mid-blink). The selected frame should look like it was intentionally photographed.
2. Content over faces: Prefer slides, diagrams, charts, code, demos, or screen shares over talking-head shots
3. Relevance: The image should directly relate to the section's content
4. Visual clarity: Sharp, well-lit, readable text if present
5. Information density: Prefer frames that convey meaningful information
6. If all candidates are talking-head shots, pick the one where the speaker looks most natural and composed

Respond in JSON format:
{{
  "selections": [
    {{
      "section_index": 0,
      "selected_image": "filename.jpg",
      "caption": "A concise, descriptive caption in {lang} that explains what is shown in the image and how it relates to the section content"
    }}
  ]
}}

Caption guidelines:
- Write in {lang}
- Be specific about what's visible (e.g., "Claude Code의 아키텍처를 보여주는 다이어그램" not "관련 이미지")
- If it's a talking-head shot, describe the context (e.g., "Boris Cherny가 AI 안전성 3단계 모델에 대해 설명하는 장면")
- Keep captions under 50 characters when possible

IMPORTANT: Return ONLY valid JSON, no markdown code fences."""


def select_images(
    section_frames: dict[int, list[Path]],
    summary: StructuredSummary,
    config: YTSConfig,
    cache_dir: Path,
    lang: str = "ko",
) -> dict[int, tuple[Path, str]]:
    """Select best image per section using Claude Vision.

    Returns:
        dict mapping section index to (selected_image_path, caption).
    """
    # Check cache
    cache_path = cache_dir / "selected_images.json"
    if cache_path.exists():
        logger.info("Using cached image selections")
        cached = json.loads(cache_path.read_text())
        result = {}
        for entry in cached["selections"]:
            idx = entry["section_index"]
            img_path = cache_dir / "captures" / entry["selected_image"]
            if img_path.exists():
                result[idx] = (img_path, entry["caption"])
        return result

    client = anthropic.Anthropic(api_key=config.anthropic_api_key)

    # Build the request — batch sections to minimize API calls
    content_blocks: list[dict] = []
    sections_with_frames: list[int] = []

    for idx, frames in sorted(section_frames.items()):
        if not frames:
            continue

        section = summary.sections[idx]
        sections_with_frames.append(idx)

        # Add section context as text
        content_blocks.append({
            "type": "text",
            "text": f"\n--- Section {idx}: {section.title} ---\nSummary: {section.summary}\nCandidate images:",
        })

        # Add each candidate image
        for frame_path in frames:
            img_data = _prepare_image(frame_path)
            if img_data:
                content_blocks.append({
                    "type": "text",
                    "text": f"Image: {frame_path.name}",
                })
                content_blocks.append({
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": img_data["media_type"],
                        "data": img_data["data"],
                    },
                })

    if not content_blocks:
        logger.warning("No frames available for Vision selection")
        return {}

    prompt = SELECTION_PROMPT.format(lang=lang)

    logger.info("Sending %d sections with frames to Claude Vision...", len(sections_with_frames))

    response = client.messages.create(
        model=config.model,
        max_tokens=2048,
        system=prompt,
        messages=[{"role": "user", "content": content_blocks}],
    )

    response_text = response.content[0].text.strip()

    # Strip markdown code fences if present
    if response_text.startswith("```"):
        lines = response_text.split("\n")
        lines = [l for l in lines[1:] if l.strip() != "```"]
        response_text = "\n".join(lines)

    data = json.loads(response_text)

    # Cache the selections
    cache_path.write_text(json.dumps(data, ensure_ascii=False, indent=2))

    # Build result
    result = {}
    for entry in data["selections"]:
        idx = entry["section_index"]
        img_path = cache_dir / "captures" / entry["selected_image"]
        if img_path.exists():
            result[idx] = (img_path, entry["caption"])
        else:
            logger.warning("Selected image not found: %s", entry["selected_image"])

    logger.info("Selected %d images with captions", len(result))
    return result


def convert_to_webp(
    src: Path,
    dst: Path,
    quality: int = 80,
    max_width: int = 1200,
) -> Path:
    """Convert image to WebP with optional resize."""
    img = Image.open(src)

    # Resize if wider than max_width
    if img.width > max_width:
        ratio = max_width / img.width
        new_size = (max_width, int(img.height * ratio))
        img = img.resize(new_size, Image.LANCZOS)

    dst.parent.mkdir(parents=True, exist_ok=True)
    img.save(dst, "WEBP", quality=quality)
    return dst


def _prepare_image(path: Path, max_size: int = 1200) -> dict | None:
    """Prepare image for Claude Vision API — resize and encode to base64."""
    try:
        img = Image.open(path)

        # Resize for API efficiency
        if max(img.width, img.height) > max_size:
            ratio = max_size / max(img.width, img.height)
            new_size = (int(img.width * ratio), int(img.height * ratio))
            img = img.resize(new_size, Image.LANCZOS)

        # Save to bytes
        import io
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=85)
        data = base64.b64encode(buf.getvalue()).decode("utf-8")

        return {"media_type": "image/jpeg", "data": data}
    except Exception as e:
        logger.warning("Failed to prepare image %s: %s", path, e)
        return None
