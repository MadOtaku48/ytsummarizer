"""CLI entrypoint for YTSummarizer."""

from __future__ import annotations

import logging
from pathlib import Path

import typer

from yts.config import YTSConfig
from yts.pipeline import YTSPipeline

app = typer.Typer(
    name="yts",
    help="YTSummarizer — YouTube video summarizer that generates structured markdown.",
    add_completion=False,
)


def _setup_logging(verbose: bool = False) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
    )


@app.command()
def main(
    source: str = typer.Argument(..., help="YouTube URL or local video file path"),
    lang: str = typer.Option(None, "--lang", "-l", help="Output language (default: ko)"),
    no_images: bool = typer.Option(False, "--no-images", help="Text-only summary, no image capture"),
    output: Path = typer.Option(None, "--output", "-o", help="Output directory"),
    style: str = typer.Option(None, "--style", "-s", help="Summary style: brief or detailed"),
    stt: str = typer.Option(None, "--stt", help="STT engine: auto, mlx, or whisper"),
    force: bool = typer.Option(False, "--force", "-f", help="Force re-process, ignore cache"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Verbose logging"),
    open_html: bool = typer.Option(False, "--open", help="Open HTML result in browser after completion"),
) -> None:
    """Summarize a YouTube video or local video file into structured markdown + HTML."""
    _setup_logging(verbose)

    config = YTSConfig()

    if not config.anthropic_api_key:
        typer.echo("Error: ANTHROPIC_API_KEY not set. Check ~/AIAKIMOTO/.env or environment.", err=True)
        raise typer.Exit(1)

    if stt:
        config.stt.engine = stt

    def on_progress(stage: str, msg: str) -> None:
        typer.echo(f"[{stage}] {msg}")

    pipeline = YTSPipeline(config=config, on_progress=on_progress)

    try:
        result = pipeline.run(
            source=source,
            output_dir=output or config.output_dir,
            lang=lang,
            style=style,
            no_images=no_images,
            force=force,
        )
        typer.echo(f"\n✅ Summary saved to: {result.output_dir}/")
        typer.echo(f"   Markdown: {result.markdown_path}")
        typer.echo(f"   HTML:     {result.output_dir}/summary.html")

        if open_html:
            import subprocess
            subprocess.run(["open", str(result.output_dir / "summary.html")])

    except Exception as e:
        typer.echo(f"\n❌ Error: {e}", err=True)
        if verbose:
            import traceback
            traceback.print_exc()
        raise typer.Exit(1)


if __name__ == "__main__":
    app()
