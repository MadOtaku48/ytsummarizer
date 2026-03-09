# YTSummarizer 통합 가이드

## 프로젝트 개요

YTSummarizer는 YouTube 영상(또는 로컬 비디오)을 구조화된 마크다운 + HTML 요약 문서로 변환하는 독립 패키지입니다.

### 파이프라인 흐름

```
입력 (YouTube URL 또는 로컬 파일)
  ↓
Stage 1: yt-dlp → 메타데이터 + 자막 다운로드
  ↓ (자막 없으면)
Stage 1-B: ffmpeg 오디오 추출 → mlx-whisper STT
  ↓
Stage 2: Claude Sonnet API → 구조화 요약 JSON
  ↓
Stage 3: ffmpeg → 섹션별 후보 프레임 추출
  ↓
Stage 4: Claude Vision → 최적 이미지 선별 + 캡션
  ↓
Stage 5: Jinja2 → markdown + HTML 렌더링
  ↓
output/{VIDEO_ID}/summary.md, summary.html, images/
```

### 출력 구조

```
output/{VIDEO_ID}/
  summary.md          # Obsidian 호환 마크다운
  summary.html        # 브라우저에서 바로 열 수 있는 HTML
  metadata.json       # 처리 메타데이터 (태그, 모델, 처리시간 등)
  images/
    section_01.webp    # 섹션별 대표 캡처 (WebP, 1200px 이하)
    ...
  .cache/              # 스테이지별 중간 결과 캐시
```

---

## 텔레그램 봇 통합 방법

### 1. 설치

KB 봇 프로젝트에서 ytsummarizer를 의존성으로 추가:

```bash
# 로컬 패키지로 설치 (개발 중)
pip install -e /path/to/ytsummarizer

# 또는 나중에 PyPI/git으로
pip install git+https://github.com/username/ytsummarizer.git
```

### 2. 기본 사용법 (Python API)

```python
from yts.pipeline import YTSPipeline
from yts.config import YTSConfig

config = YTSConfig()
pipeline = YTSPipeline(config=config)

# YouTube URL
result = pipeline.run("https://www.youtube.com/watch?v=VIDEO_ID")

# 로컬 파일도 가능
result = pipeline.run("/path/to/video.mp4")

# 결과 접근
result.markdown_path   # Path: output/VIDEO_ID/summary.md
result.html_path       # Path: output/VIDEO_ID/summary.html
result.output_dir      # Path: output/VIDEO_ID/
result.text            # str: 인덱싱용 플레인텍스트
result.summary         # StructuredSummary: 구조화된 요약 객체
result.metadata        # VideoMetadata: 영상 메타데이터
```

### 3. aiogram 핸들러 예시

```python
import re
from pathlib import Path

from aiogram import Router, types, F
from aiogram.enums import ParseMode

from yts.pipeline import YTSPipeline
from yts.config import YTSConfig

router = Router()
YOUTUBE_RE = re.compile(r"https?://(?:www\.)?(?:youtube\.com/watch\?v=|youtu\.be/)[\w-]+")


@router.message(F.text.regexp(YOUTUBE_RE))
async def handle_youtube(message: types.Message):
    url = YOUTUBE_RE.search(message.text).group()

    status = await message.answer("영상 요약 처리를 시작합니다... ⏳")

    config = YTSConfig()
    pipeline = YTSPipeline(
        config=config,
        on_progress=lambda stage, msg: None,  # 또는 status 메시지 업데이트
    )

    # 백그라운드 실행 (봇 응답성 유지)
    import asyncio
    result = await asyncio.to_thread(
        pipeline.run,
        source=url,
        output_dir=Path("output"),
    )

    # 결과 전송
    await status.edit_text(f"✅ 요약 완료: {result.metadata.title}")

    # 마크다운 텍스트 전송 (텔레그램 메시지 한도 4096자 고려)
    summary_text = result.text
    if len(summary_text) > 4000:
        summary_text = summary_text[:4000] + "\n\n... (전문은 파일 참조)"

    await message.answer(summary_text)

    # 파일로 전송 (선택)
    md_file = types.FSInputFile(result.markdown_path, filename="summary.md")
    await message.answer_document(md_file)
```

### 4. 진행 상황 콜백 활용

```python
async def handle_youtube_with_progress(message: types.Message):
    url = YOUTUBE_RE.search(message.text).group()
    status = await message.answer("⏳ 시작...")

    stage_messages = {
        "stage1": "📥 메타데이터/자막 다운로드 중...",
        "stage1b": "🎤 음성 인식 중 (STT)...",
        "stage2": "🤖 AI 요약 생성 중...",
        "stage3": "📸 프레임 캡처 중...",
        "stage4": "🔍 이미지 선별 중...",
        "stage5": "📝 문서 생성 중...",
        "done": "✅ 완료!",
    }

    async def update_status(stage, msg):
        emoji_msg = stage_messages.get(stage, msg)
        try:
            await status.edit_text(emoji_msg)
        except Exception:
            pass  # 텔레그램 rate limit 무시

    # on_progress는 sync callback이므로 asyncio.run_coroutine_threadsafe 필요
    import asyncio
    loop = asyncio.get_event_loop()

    def sync_progress(stage, msg):
        asyncio.run_coroutine_threadsafe(update_status(stage, msg), loop)

    config = YTSConfig()
    pipeline = YTSPipeline(config=config, on_progress=sync_progress)
    result = await asyncio.to_thread(pipeline.run, source=url)
```

### 5. Milvus/BGE-M3 인덱싱 연동

```python
# 요약 결과를 벡터 DB에 인덱싱
from your_kb_module import embed_and_store

result = pipeline.run(url)

# result.text 에 인덱싱용 플레인텍스트가 이미 준비되어 있음
embed_and_store(
    text=result.text,
    metadata={
        "source": "youtube",
        "video_id": result.video_id,
        "title": result.metadata.title,
        "channel": result.metadata.channel,
        "tags": result.summary.tags,
        "url": result.metadata.url,
    },
)
```

### 6. Obsidian Vault 자동 저장

```python
import shutil
from pathlib import Path

OBSIDIAN_VAULT = Path.home() / "Documents" / "ObsidianVault" / "YouTube"

def save_to_obsidian(result):
    """결과물을 Obsidian vault에 복사."""
    dest = OBSIDIAN_VAULT / result.video_id
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(result.output_dir, dest)
    return dest
```

---

## 설정

### 환경변수

- `ANTHROPIC_API_KEY` — 필수. `~/AIAKIMOTO/.env`에서 자동 로드됨.

### 설정 파일

`~/.config/yts/config.toml` — 전체 옵션:

```toml
[general]
output_dir = "output"
default_lang = "ko"        # 출력 언어
style = "detailed"          # brief | detailed

[api]
model = "claude-sonnet-4-20250514"

[video]
max_resolution = 720

[capture]
image_quality = 80
max_width = 1200
blur_threshold = 100
max_candidates_per_section = 8

[stt]
engine = "auto"             # auto | mlx | whisper
whisper_model = "medium"
```

### CLI 옵션

```bash
yts URL                        # 기본 실행 (YouTube)
yts /path/to/video.mp4         # 로컬 파일
yts URL --lang en              # 영어로 요약
yts URL --no-images            # 이미지 없이
yts URL --style brief          # 간략 요약
yts URL --stt mlx              # STT 엔진 지정
yts URL --force                # 캐시 무시
yts URL --open                 # 완료 후 HTML 열기
```

---

## 데이터 모델

### PipelineResult

| 필드 | 타입 | 설명 |
|------|------|------|
| `video_id` | `str` | 영상 ID (YouTube) 또는 생성된 ID (로컬) |
| `metadata` | `VideoMetadata` | 영상 메타데이터 |
| `summary` | `StructuredSummary` | 구조화된 요약 |
| `markdown_path` | `Path` | summary.md 경로 |
| `html_path` | `Path` | summary.html 경로 |
| `output_dir` | `Path` | 출력 디렉토리 |
| `text` | `str` | 인덱싱용 플레인텍스트 |

### StructuredSummary

```python
{
    "tldr": "전체 요약 (5-7문장)",
    "sections": [
        {
            "title": "섹션 제목",
            "start_time": 754,      # seconds
            "end_time": 1124,
            "summary": "섹션 요약",
            "key_points": [{"text": "포인트", "timestamp": 781}],
            "caption": "이미지 캡션",
        }
    ],
    "tags": ["tag1", "tag2"]
}
```

---

## 비용 참고 (영상 1편)

| 항목 | 예상 비용 |
|------|----------|
| Claude Sonnet 요약 (30분 영상) | ~$0.02-0.05 |
| Claude Vision 이미지 선별 | ~$0.03-0.08 |
| 로컬 STT (mlx-whisper) | 무료 |
| **합계** | **~$0.05-0.13** |
