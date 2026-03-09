# YTSummarizer

YouTube 영상(또는 로컬 비디오)을 구조화된 마크다운 + HTML 요약 문서로 변환하는 CLI 도구.

자막 추출 → LLM 요약 → 하이라이트 캡처 → Vision 이미지 선별 → 마크다운/HTML 렌더링 파이프라인을 거쳐, 영상 한 편을 구조화된 블로그 포스트 형태로 변환합니다.

## Features

- **5-stage 파이프라인** — 자막 → Claude API 요약 → 프레임 캡처 → Vision 이미지 선별 → 렌더링
- **STT fallback** — 자막 없는 영상도 mlx-whisper(Apple Silicon GPU)로 자동 음성 인식
- **이미지 + 캡션** — 섹션별 대표 프레임을 Vision API로 선별, 한국어 캡션 자동 생성
- **듀얼 출력** — Obsidian 호환 마크다운 + 브라우저용 HTML 동시 생성
- **로컬 파일 지원** — YouTube URL뿐 아니라 로컬 비디오 파일도 처리
- **스테이지별 캐싱** — 중간 결과 캐시로 재실행 시 API 비용 절약, 이어하기 지원
- **타임스탬프 링크** — 각 섹션/포인트에서 YouTube 해당 시점으로 바로 점프

## Quick Start

### 요구사항

- Python 3.11+
- ffmpeg, yt-dlp
- `ANTHROPIC_API_KEY` 환경변수

### 설치

```bash
git clone https://github.com/MadOtaku48/ytsummarizer.git
cd ytsummarizer
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
```

### 사용법

```bash
# YouTube 영상 요약
yts "https://www.youtube.com/watch?v=VIDEO_ID"

# 완료 후 브라우저에서 HTML 열기
yts "https://www.youtube.com/watch?v=VIDEO_ID" --open

# 로컬 비디오 파일
yts /path/to/video.mp4

# 텍스트만 (이미지 없이, 빠름)
yts "URL" --no-images

# 간략 요약
yts "URL" --style brief

# 영어로 출력
yts "URL" --lang en

# 캐시 무시하고 재처리
yts "URL" --force
```

## Output

```
output/{VIDEO_ID}/
  summary.md          # Obsidian 호환 마크다운
  summary.html        # 브라우저용 HTML (다크 테마)
  metadata.json       # 처리 메타데이터
  images/
    section_01.webp    # 섹션별 대표 캡처 이미지
    ...
  .cache/              # 스테이지별 중간 결과 캐시
```

## Sample Output

[examples/sample_output.html](examples/sample_output.html) — Lenny's Podcast의 Boris Cherny(Head of Claude Code) 인터뷰 요약 예시

![Sample Output](examples/images/section_01.webp)

## Pipeline

```
입력 (YouTube URL / 로컬 파일)
  ↓
Stage 1: yt-dlp → 메타데이터 + 자막
  ↓ (자막 없으면)
Stage 1-B: ffmpeg → mlx-whisper STT
  ↓
Stage 2: Claude Sonnet → 구조화 요약 JSON
  ↓
Stage 3: ffmpeg → 섹션별 후보 프레임 추출
  ↓
Stage 4: Claude Vision → 최적 이미지 선별 + 캡션
  ↓
Stage 5: Jinja2 → markdown + HTML
```

## Configuration

`~/.config/yts/config.toml`:

```toml
[general]
output_dir = "output"
default_lang = "ko"
style = "detailed"          # brief | detailed

[api]
model = "claude-sonnet-4-20250514"

[capture]
image_quality = 80
max_width = 1200
blur_threshold = 100
max_candidates_per_section = 8

[stt]
engine = "auto"             # auto | mlx | whisper
```

## Cost

| 항목 | 예상 비용 (영상 1편) |
|------|---------------------|
| Claude Sonnet 요약 (30분 영상) | ~$0.02-0.05 |
| Claude Vision 이미지 선별 | ~$0.03-0.08 |
| 로컬 STT (mlx-whisper) | 무료 |
| **합계** | **~$0.05-0.13** |

## Integration

텔레그램 봇 등 외부 시스템 통합 방법은 [INTEGRATION.md](INTEGRATION.md) 참조.

```python
from yts.pipeline import YTSPipeline

pipeline = YTSPipeline()
result = pipeline.run("https://www.youtube.com/watch?v=VIDEO_ID")

result.markdown_path  # summary.md 경로
result.html_path      # summary.html 경로
result.text           # 인덱싱용 플레인텍스트
result.summary        # 구조화된 요약 객체
```

## Tech Stack

| 컴포넌트 | 도구 |
|----------|------|
| 영상/자막 다운로드 | yt-dlp |
| 오디오/프레임 처리 | ffmpeg |
| STT (Apple Silicon) | mlx-whisper |
| LLM 요약 | Claude Sonnet (Anthropic API) |
| 이미지 선별 | Claude Vision |
| 이미지 변환 | Pillow |
| 템플릿 렌더링 | Jinja2 |
| CLI | Typer |
| 설정 관리 | pydantic-settings |
