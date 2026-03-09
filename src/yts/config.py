"""Configuration management for YTSummarizer."""

from __future__ import annotations

import logging
from pathlib import Path

from dotenv import load_dotenv
from pydantic import Field
from pydantic_settings import BaseSettings

logger = logging.getLogger(__name__)

# Load .env from ~/AIAKIMOTO/.env
load_dotenv(Path.home() / "AIAKIMOTO" / ".env")

CONFIG_PATH = Path.home() / ".config" / "yts" / "config.toml"


def _load_toml() -> dict:
    """Load config.toml if it exists."""
    if not CONFIG_PATH.exists():
        return {}
    try:
        import tomllib
    except ModuleNotFoundError:
        import tomli as tomllib  # type: ignore[no-redef]
    with open(CONFIG_PATH, "rb") as f:
        return tomllib.load(f)


_toml = _load_toml()


class GeneralSettings(BaseSettings):
    output_dir: Path = Path(_toml.get("general", {}).get("output_dir", "output"))
    default_lang: str = _toml.get("general", {}).get("default_lang", "ko")
    style: str = _toml.get("general", {}).get("style", "detailed")


class APISettings(BaseSettings):
    anthropic_api_key: str = Field(default="", alias="ANTHROPIC_API_KEY")
    model: str = _toml.get("api", {}).get("model", "claude-sonnet-4-20250514")


class VideoSettings(BaseSettings):
    max_resolution: int = _toml.get("video", {}).get("max_resolution", 720)
    download_format: str = _toml.get("video", {}).get("download_format", "mp4")


class CaptureSettings(BaseSettings):
    image_format: str = _toml.get("capture", {}).get("image_format", "webp")
    image_quality: int = _toml.get("capture", {}).get("image_quality", 80)
    max_width: int = _toml.get("capture", {}).get("max_width", 1200)
    blur_threshold: int = _toml.get("capture", {}).get("blur_threshold", 100)
    max_candidates_per_section: int = _toml.get("capture", {}).get("max_candidates_per_section", 8)


class STTSettings(BaseSettings):
    engine: str = _toml.get("stt", {}).get("engine", "auto")
    whisper_model: str = _toml.get("stt", {}).get("whisper_model", "medium")


class YTSConfig:
    def __init__(self) -> None:
        self.general = GeneralSettings()
        self.api = APISettings()
        self.video = VideoSettings()
        self.capture = CaptureSettings()
        self.stt = STTSettings()

        if CONFIG_PATH.exists():
            logger.info("Loaded config from %s", CONFIG_PATH)

    @property
    def output_dir(self) -> Path:
        return self.general.output_dir

    @property
    def anthropic_api_key(self) -> str:
        return self.api.anthropic_api_key

    @property
    def model(self) -> str:
        return self.api.model
