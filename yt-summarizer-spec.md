# YTSummarizer — 유튜브 영상 요약 마크다운 생성기

## 프로젝트 개요

유튜브 링크를 입력하면 영상을 시청하지 않고도 핵심 내용을 파악할 수 있는 마크다운 문서를 자동 생성하는 CLI 도구. 자막 추출 → LLM 요약 → 하이라이트 캡처 → Vision 기반 이미지 선별 → 마크다운 렌더링의 파이프라인을 거쳐, 영상 한 편을 구조화된 블로그 포스트 형태로 변환한다.

---

## Phase 1: CLI 도구 (MVP)

### 사용법

```bash
# 기본 사용
yts https://www.youtube.com/watch?v=VIDEO_ID

# 옵션
yts URL --lang ko          # 출력 언어 지정 (기본: 자막 원본 언어)
yts URL --no-images        # 이미지 없이 텍스트 요약만
yts URL --output ./my-dir  # 출력 디렉토리 지정
yts URL --stt whisper      # STT 엔진 강제 지정 (whisper|mlx)
yts URL --style detailed   # 요약 스타일 (brief|detailed, 기본: detailed)
```

### 출력 구조

```
output/
  {VIDEO_ID}/
    summary.md              # 최종 마크다운 문서
    images/
      section_01.webp        # 섹션별 대표 캡처 이미지
      section_02.webp
      ...
    metadata.json            # 영상 메타데이터 + 처리 로그
```

### 마크다운 출력 포맷

```markdown
# {영상 제목}

> **채널**: {채널명} | **게시일**: {날짜} | **길이**: {HH:MM:SS}
> **원본**: [유튜브 링크](URL)

## TL;DR
{3-5문장 핵심 요약}

## 목차
- [섹션 1 제목](#섹션-1)
- [섹션 2 제목](#섹션-2)
- ...

## 섹션 1 제목 [▶ 12:34](https://youtu.be/ID?t=754)

![섹션 1 캡처](images/section_01.webp)

{해당 섹션의 구조화된 요약}

**핵심 포인트:**
- 포인트 1 [▶ 13:01](https://youtu.be/ID?t=781)
- 포인트 2 [▶ 14:22](https://youtu.be/ID?t=862)

---

## 섹션 2 제목 [▶ 18:45](https://youtu.be/ID?t=1125)

![섹션 2 캡처](images/section_02.webp)

{해당 섹션의 구조화된 요약}

...
```

---

## 파이프라인 상세

### Stage 1: 영상 메타데이터 및 자막 추출

**도구**: `yt-dlp`

```
입력: YouTube URL
출력: metadata.json, subtitle.vtt (또는 .srt)
```

- `yt-dlp`로 메타데이터(제목, 채널, 길이, 게시일, 썸네일 URL) 추출
- 자막 다운로드 우선순위:
  1. 수동 자막 (원본 언어)
  2. 자동 생성 자막 (auto-generated)
  3. 자막 없음 → Stage 1-B (STT Fallback)로 이동
- 자막 포맷: VTT 또는 SRT (타임스탬프 포함 필수)
- 영상 다운로드: 720p 이하 (캡처용이므로 고해상도 불필요, 용량 절약)

### Stage 1-B: STT Fallback (자막 없는 영상)

**도구**: `mlx-audio` (Apple Silicon 우선) / `openai-whisper` (범용 fallback)

```
입력: 영상 파일 (또는 추출된 오디오)
출력: 타임스탬프 포함 자막 텍스트
```

- `ffmpeg`로 영상에서 오디오 트랙 분리 (mp3/wav)
- STT 엔진 선택 로직:
  1. Apple Silicon 감지 → `mlx-audio` 사용
  2. 그 외 → `whisper` (로컬) 사용
  3. `--stt` 옵션으로 강제 지정 가능
- 출력은 Stage 1의 자막 포맷과 동일한 형태로 정규화
- word-level 타임스탬프 지원 여부에 따라 정밀도 차이 발생 → 메타데이터에 기록

### Stage 2: LLM 기반 구조화 요약

**도구**: Claude API (claude-sonnet-4-20250514)

```
입력: 자막 텍스트 (타임스탬프 포함)
출력: 구조화된 요약 JSON
```

**프롬프트 전략:**

자막 전문을 Claude에 전달하고, 아래 JSON 스키마로 응답 요청:

```json
{
  "tldr": "3-5문장 전체 요약",
  "sections": [
    {
      "title": "섹션 제목",
      "start_time": 754,
      "end_time": 1124,
      "summary": "해당 섹션 요약 (2-4문장)",
      "key_points": [
        {
          "text": "핵심 포인트 설명",
          "timestamp": 781
        }
      ],
      "capture_timestamps": [750, 752, 754, 756, 758, 800, 850, 900]
    }
  ],
  "tags": ["태그1", "태그2"]
}
```

- `capture_timestamps`: 해당 섹션에서 시각적으로 의미 있는 장면이 나올 것으로 예상되는 시점들
- 자막이 긴 경우(200K 토큰 초과 예상 시) 청크 분할 후 병합 전략 적용
- 시스템 프롬프트에서 출력 언어 지정

### Stage 3: 하이라이트 프레임 추출

**도구**: `ffmpeg`

```
입력: 영상 파일, capture_timestamps 리스트
출력: 섹션별 후보 이미지 (JPEG/PNG)
```

- 각 `capture_timestamp` 전후로 프레임 추출
  - 기본: 해당 타임스탬프 정확히 1프레임
  - LLM이 지정한 timestamp가 여러 개이므로 추가 보간 불필요
- 추출 명령 예시:
  ```bash
  ffmpeg -ss {timestamp} -i video.mp4 -frames:v 1 -q:v 2 frame_{ts}.jpg
  ```
- 후보 이미지를 섹션별로 그룹화
- 전처리: 너무 어둡거나 블러된 프레임 자동 필터링 (선택적)
  - OpenCV로 Laplacian variance 계산 → 임계값 이하 제거

### Stage 4: Vision 기반 이미지 선별

**도구**: Claude Vision API (claude-sonnet-4-20250514)

```
입력: 섹션별 후보 이미지들 + 섹션 요약 텍스트
출력: 섹션당 최적 이미지 1장 선택
```

- 섹션별로 후보 이미지(최대 8장)를 Claude Vision에 전달
- 프롬프트: "다음 요약 내용을 가장 잘 표현하는 이미지를 선택하세요"
- 선택 기준:
  - 텍스트 내용과의 관련성
  - 시각적 선명도 / 정보량
  - 발표자가 아닌 콘텐츠(슬라이드, 도표 등) 우선
- 배치 처리: 여러 섹션을 한 번의 API 콜로 처리 가능 (토큰 한도 내에서)
- 선택된 이미지를 WebP로 변환 (품질 80, 최대 너비 1200px)

### Stage 5: 마크다운 생성

**도구**: Python (Jinja2 템플릿)

```
입력: 구조화 요약 JSON + 선별된 이미지
출력: summary.md
```

- Jinja2 템플릿에 데이터 바인딩
- 이미지 경로는 상대경로 (`images/section_01.webp`)
- 타임스탬프 링크는 `https://youtu.be/{VIDEO_ID}?t={seconds}` 형식
- metadata.json 생성:
  ```json
  {
    "video_id": "...",
    "title": "...",
    "channel": "...",
    "url": "...",
    "processed_at": "2025-03-09T12:00:00Z",
    "stt_engine": null,
    "sections_count": 5,
    "total_captures": 12,
    "model": "claude-sonnet-4-20250514",
    "tags": ["tag1", "tag2"]
  }
  ```

---

## 기술 스택

| 컴포넌트 | 도구 | 비고 |
|----------|------|------|
| 영상/자막 다운로드 | yt-dlp | Python 라이브러리로 사용 |
| 오디오 추출/프레임 캡처 | ffmpeg | subprocess 호출 |
| STT (Apple Silicon) | mlx-audio | 로컬 실행, word-level timestamp 확인 필요 |
| STT (범용) | openai-whisper | 로컬 또는 API |
| LLM 요약 | Claude API (Sonnet) | anthropic Python SDK |
| 이미지 선별 | Claude Vision API | 동일 SDK, 멀티모달 |
| 이미지 처리 | Pillow | WebP 변환, 리사이즈 |
| 블러 감지 (선택) | OpenCV | Laplacian variance |
| 템플릿 렌더링 | Jinja2 | 마크다운 템플릿 |
| CLI 프레임워크 | Click 또는 Typer | 인자 파싱, 도움말 |
| 설정 관리 | pydantic-settings | 환경변수/설정 파일 |

### 의존성 (시스템)

```bash
# macOS
brew install ffmpeg yt-dlp

# Ubuntu/Debian
apt install ffmpeg
pip install yt-dlp
```

### Python 패키지

```
anthropic>=0.40.0
yt-dlp>=2024.0
Pillow>=10.0
Jinja2>=3.1
typer>=0.12
pydantic-settings>=2.0
opencv-python-headless>=4.9    # 선택: 블러 감지용
mlx-audio>=0.1                 # 선택: Apple Silicon STT
openai-whisper>=20231117       # 선택: 범용 STT
```

---

## 설정 파일

`~/.config/yts/config.toml`

```toml
[general]
output_dir = "~/Documents/yts-output"
default_lang = "ko"
style = "detailed"              # brief | detailed

[api]
anthropic_api_key = "sk-ant-..."  # 또는 환경변수 ANTHROPIC_API_KEY
model = "claude-sonnet-4-20250514"

[video]
max_resolution = 720
download_format = "mp4"

[capture]
image_format = "webp"
image_quality = 80
max_width = 1200
blur_threshold = 100            # Laplacian variance, 0이면 비활성화
max_candidates_per_section = 8

[stt]
engine = "auto"                 # auto | mlx | whisper
whisper_model = "medium"        # tiny | base | small | medium | large
```

---

## 에러 처리

| 상황 | 처리 |
|------|------|
| 유료/연령 제한 영상 | 에러 메시지 + yt-dlp 쿠키 설정 안내 |
| 자막 없음 + STT 실패 | 에러 종료, 수동 자막 파일 지정 옵션 안내 |
| Claude API 한도 초과 | 재시도 (exponential backoff, 최대 3회) |
| ffmpeg 프레임 추출 실패 | 해당 섹션 이미지 없이 진행, 경고 로그 |
| 영상 길이 > 3시간 | 경고 표시 후 진행 (API 비용 안내) |
| 네트워크 오류 | 재시도 + 중간 결과 캐싱 (이어하기 지원) |

### 캐싱/중간 결과

각 스테이지의 중간 결과를 `{VIDEO_ID}/.cache/`에 저장하여 재실행 시 이어서 처리:

```
.cache/
  metadata.json          # Stage 1 완료
  subtitle.vtt           # Stage 1 완료
  video.mp4              # Stage 1 완료
  summary_structured.json # Stage 2 완료
  captures/              # Stage 3 완료
    section_01_*.jpg
    ...
  selected_images.json   # Stage 4 완료
```

`--force` 옵션으로 캐시 무시하고 전체 재처리.

---

## Phase 2: 텔레그램 봇 통합 (차후)

기존 지식 관리 텔레그램 봇에 유튜브 링크 핸들러 추가:

```
사용자: https://www.youtube.com/watch?v=VIDEO_ID 전송
봇: "영상 요약 처리를 시작합니다... ⏳"
봇: [진행 상황 업데이트]
봇: 요약 마크다운 + 이미지 전송 또는 HTML 렌더링 링크 제공
```

### 통합 포인트

- **aiogram 핸들러**: YouTube URL 패턴 감지 → CLI 파이프라인 호출
- **Obsidian 저장**: 생성된 마크다운을 Obsidian vault에 자동 저장
- **BGE-M3 인덱싱**: 요약 텍스트를 기존 Milvus Lite에 임베딩하여 검색 가능하게
- **진행 상황 알림**: 각 스테이지 완료 시 텔레그램 메시지 업데이트

### Phase 2 추가 고려사항

- 큐 관리: 여러 영상 동시 요청 시 처리 순서 관리 (asyncio Queue)
- 용량 제한: 텔레그램 파일 전송 한도(50MB) 고려한 이미지 최적화
- 비동기 처리: 봇 응답성 유지를 위해 파이프라인은 백그라운드 태스크로 실행

---

## 프로젝트 구조

```
ytsummarizer/
├── pyproject.toml
├── README.md
├── src/
│   └── yts/
│       ├── __init__.py
│       ├── cli.py               # Typer CLI 엔트리포인트
│       ├── config.py            # 설정 관리 (pydantic-settings)
│       ├── pipeline.py          # 메인 파이프라인 오케스트레이션
│       ├── downloader.py        # Stage 1: yt-dlp 래퍼
│       ├── stt.py               # Stage 1-B: STT fallback
│       ├── summarizer.py        # Stage 2: Claude 요약
│       ├── capturer.py          # Stage 3: ffmpeg 프레임 추출
│       ├── selector.py          # Stage 4: Vision 이미지 선별
│       ├── renderer.py          # Stage 5: 마크다운 생성
│       ├── models.py            # Pydantic 데이터 모델
│       └── templates/
│           └── summary.md.j2    # Jinja2 마크다운 템플릿
└── tests/
    ├── test_downloader.py
    ├── test_summarizer.py
    └── fixtures/
        └── sample_subtitle.vtt
```

---

## 개발 로드맵

### Phase 1-A: 최소 동작 (1-2주)

- [ ] Stage 1 (yt-dlp 다운로드/자막) 구현
- [ ] Stage 2 (Claude 요약) 구현 + 프롬프트 튜닝
- [ ] Stage 5 (마크다운 렌더링) 구현
- [ ] CLI 기본 동작: `yts URL` → 텍스트 전용 마크다운 생성

### Phase 1-B: 이미지 추가 (1주)

- [ ] Stage 3 (ffmpeg 캡처) 구현
- [ ] Stage 4 (Vision 선별) 구현
- [ ] 이미지 포함 마크다운 생성

### Phase 1-C: 안정화 (1주)

- [ ] STT fallback 구현
- [ ] 캐싱/이어하기 구현
- [ ] 에러 처리 강화
- [ ] 설정 파일 지원

### Phase 2: 텔레그램 통합

- [ ] aiogram 핸들러 추가
- [ ] Obsidian 자동 저장
- [ ] Milvus 인덱싱 연동

---

## 비용 추정 (영상 1편 기준)

| 항목 | 예상 비용 |
|------|----------|
| Claude Sonnet 요약 (30분 영상 자막) | ~$0.02-0.05 |
| Claude Vision 이미지 선별 (5섹션 × 8후보) | ~$0.03-0.08 |
| **합계** | **~$0.05-0.13** |

- 로컬 STT(Whisper/mlx-audio) 사용 시 추가 비용 없음
- yt-dlp, ffmpeg 무료
