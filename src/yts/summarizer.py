"""Stage 2: LLM-based structured summarization using Claude API."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import anthropic

from yts.config import YTSConfig
from yts.models import StructuredSummary

logger = logging.getLogger(__name__)

SYSTEM_PROMPT_TEMPLATE = """You are a professional video content analyst and writer. Your task is to create a rich, detailed structured summary of a YouTube video based on its subtitles — as if writing a high-quality blog post that lets a reader fully understand the video without watching it.

Output language: {lang}
Summary style: {style}

Analyze the subtitles and produce a JSON response with the following structure:
{{
  "tldr": "5-7 sentence comprehensive overview covering the main thesis, key arguments, and conclusions",
  "sections": [
    {{
      "title": "Section title — specific and descriptive, not generic",
      "start_time": <start_seconds>,
      "end_time": <end_seconds>,
      "summary": "Detailed summary of this section",
      "key_points": [
        {{
          "text": "Key point with enough context to be understood standalone",
          "timestamp": <seconds>
        }}
      ],
      "capture_timestamps": [<seconds>, ...]
    }}
  ],
  "tags": ["tag1", "tag2", ...]
}}

Guidelines:
- Divide the video into logical sections based on topic changes (typically 5-10 sections)
- Section titles should be specific and informative (e.g., "Claude Code가 GitHub 커밋 4%를 차지하기까지" not "소개")
- start_time and end_time should be integers (seconds)
- key_points: 3-6 per section, each with enough context to understand without reading the summary
- key_points timestamps should reference specific moments in the subtitles
- capture_timestamps: suggest 4-8 timestamps per section where visually meaningful frames are likely to appear — prioritize moments with slides, diagrams, demos, screen shares, or visual transitions over talking-head shots
- tags: 5-10 specific topic tags (not generic like "technology")

Summary depth by style:
- "brief": 2-3 sentences per section, focus on conclusions
- "detailed": 4-8 sentences per section. Include:
  - The speaker's main argument or claim
  - Supporting evidence, examples, or anecdotes they use
  - Any notable quotes or striking statements (paraphrased)
  - Connections to other sections or broader themes
  - Practical takeaways or actionable insights if present

IMPORTANT: Return ONLY valid JSON, no markdown code fences or extra text."""


def summarize(
    subtitle_text: str,
    config: YTSConfig,
    cache_dir: Path | None = None,
    lang: str = "ko",
    style: str = "detailed",
) -> StructuredSummary:
    """Send subtitles to Claude API and get structured summary."""
    # Check cache
    if cache_dir:
        cache_path = cache_dir / "summary_structured.json"
        if cache_path.exists():
            logger.info("Using cached summary")
            data = json.loads(cache_path.read_text())
            return StructuredSummary.model_validate(data)

    client = anthropic.Anthropic(api_key=config.anthropic_api_key)

    system_prompt = SYSTEM_PROMPT_TEMPLATE.format(lang=lang, style=style)

    user_message = f"Here are the subtitles of the video. Please analyze and summarize:\n\n{subtitle_text}"

    logger.info("Sending subtitles to Claude API (%d chars)...", len(subtitle_text))

    response = client.messages.create(
        model=config.model,
        max_tokens=8192,
        system=system_prompt,
        messages=[{"role": "user", "content": user_message}],
    )

    response_text = response.content[0].text.strip()

    # Strip markdown code fences if present
    if response_text.startswith("```"):
        lines = response_text.split("\n")
        # Remove first and last lines (```json and ```)
        lines = [l for l in lines[1:] if l.strip() != "```"]
        response_text = "\n".join(lines)

    data = json.loads(response_text)
    summary = StructuredSummary.model_validate(data)

    # Cache result
    if cache_dir:
        cache_dir.mkdir(parents=True, exist_ok=True)
        cache_path = cache_dir / "summary_structured.json"
        cache_path.write_text(json.dumps(data, ensure_ascii=False, indent=2))
        logger.info("Cached summary to %s", cache_path)

    return summary
