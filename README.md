# 리뷰 검수기 (Review Credibility Agent)

쇼핑몰 리뷰를 그대로 복사해 붙여넣으면, **표시된 별점과 본문이 실제로 말하는 점수의 차이**를
계산하고 걸러야 할 리뷰를 찾아내는 AI 에이전트 서버.

평점 4.8짜리 상품인데 리뷰를 다 읽어보면 "배송 빨라요", "좋아요" 뿐인 경우가 있다.
이 도구는 그 괴리를 숫자로 보여준다.

![신뢰도 56점, 표시 별점 4.50 vs 본문 환산 3.45](docs/screenshot-result.png)

---

## 무엇을 하는가

리뷰 12건을 넣으면 이런 결과가 나온다.

| 항목 | 값 |
|---|---|
| 표시 평균 별점 | 4.50 |
| 본문 환산 별점 | 3.45 |
| 괴리 | **1.05점** |
| 리뷰 신뢰도 | **56 / 100** |
| 의심 리뷰 | 9건 (중복 2건 포함) |

그리고 어떤 리뷰가 왜 의심스러운지 근거와 함께 나열한다.

```
[높음] 두 번 쓰고 고장났는데 교환도 안 되고 최악입니다
       별점과 본문 감성이 어긋남 · 별점 5 vs 본문 1
[중간] 사장님이 정말 친절하시고 사은품도 챙겨주셨어요
       제품 얘기 없이 배송·응대만 언급 · 제품이 아니라 판매자를 칭찬함
```

---

## 등록된 도구 3종

에이전트는 아래 3개 도구를 직접 선택해 순서대로 호출한다.
도구 정의는 `app/tools/__init__.py`, 등록 구조는 `app/registry.py`에 있다.

### 1. `classify_reviews` — 리뷰 텍스트 분류

붙여넣은 덩어리를 개별 리뷰로 쪼개고, 별점을 뽑고, 속성을 태깅한다.

- 리뷰 분리: 빈 줄 우선, 없으면 줄 단위
- 별점 추출: `★★★★☆`, `⭐⭐⭐⭐⭐`, `별점 4.5`, `4점`, `4/5` 형식 지원
- 속성 태깅: 배송 / 품질 / 가격 / 디자인 / 사이즈 / 사용성 / 고객응대

### 2. `score_sentiment` — 감성 점수화

리뷰 본문만 보고 "이 사람은 몇 점을 줬어야 하는가"(`implied_rating`)를 계산한다.

- `llm` 모드: Claude가 리뷰별로 감성 점수·장단점·구체성을 JSON으로 반환
- `lexicon` 모드: 한국어 감성 사전 기반 규칙 채점 (API 키 없이 동작)
- `auto` 모드(기본): LLM 시도 → 실패 시 자동으로 lexicon으로 폴백

### 3. `detect_rating_gap` — 과장 리뷰 탐지

별점과 본문 감성을 맞대어 6가지 신호를 본다.

| 신호 | 설명 | 감점 |
|---|---|---|
| `rating_gap` | 별점이 본문 환산 점수보다 후함 | 45 × 괴리 폭 |
| `duplicate` | 다른 리뷰와 문장이 거의 동일 | 45 |
| `empty_praise` | 구체적 내용 없이 칭찬만 | 40 |
| `non_product_only` | 제품 얘기 없이 배송·응대만 | 30 |
| `too_short_max_rating` | 만점인데 본문 15자 미만 | 25 |
| `seller_focused` | 제품이 아니라 판매자를 칭찬 | 25 |

리뷰 한 건의 신뢰도는 `100 - 감점`(하한 0)이고, 상품 전체 신뢰도는 그 평균이다.

---

## 설치

### 요구사항

- Python 3.10 이상 (개발·검증 환경은 3.12)
- Anthropic API 키 — **없어도 서버는 뜬다.** 사전 기반 모드로 동작한다.

### 1. 내려받기

```bash
git clone https://github.com/Parksungje/reviewagent.git
cd reviewagent
```

### 2. 가상환경과 패키지

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### 3. 환경변수

```bash
cp .env.example .env
```

`.env`를 열고 키를 채운다.

```env
ANTHROPIC_API_KEY=sk-ant-...
MODEL=claude-sonnet-5-5
```

키를 안 넣으면 `/health`의 `llm_enabled`가 `false`가 되고, 사전 기반 모드로 돈다.
기능 시연에는 문제없지만 감성 채점 정확도가 떨어진다.

### 4. 실행

```bash
uvicorn app.main:app --reload --port 8000
```

브라우저에서 `http://localhost:8000` 접속. "예시 채우기"를 누르면 바로 테스트할 수 있다.

---

## API

### `GET /health`

```json
{
  "status": "ok",
  "llm_enabled": true,
  "model": "claude-sonnet-5-5",
  "tools": ["classify_reviews", "score_sentiment", "detect_rating_gap"]
}
```

### `GET /api/tools`

등록된 도구의 Anthropic tool schema를 그대로 반환한다. 도구가 제대로 등록됐는지 확인용.

### `POST /api/analyze`

에이전트 모드. Claude가 도구를 선택해 호출한 뒤 리포트를 작성한다.

```bash
curl -X POST http://localhost:8000/api/analyze \
  -H "Content-Type: application/json" \
  -d '{"text": "★★★★★ 좋아요\n★★☆☆☆ 두 번 쓰고 고장났어요", "method": "auto"}'
```

| 필드 | 타입 | 설명 |
|---|---|---|
| `text` | string | 붙여넣은 리뷰 원문 (필수) |
| `method` | string | `auto` \| `llm` \| `lexicon` (기본 `auto`) |

응답:

```jsonc
{
  "mode": "agent",              // agent | pipeline
  "model": "claude-sonnet-5-5",
  "report": "## 한 줄 요약\n...", // 마크다운 리포트
  "trace": [                     // 도구 호출 기록
    {"tool": "classify_reviews", "args": {}, "summary": "리뷰 12건 분리, ..."}
  ],
  "classified": { "count": 12, "avg_rating": 4.5, "reviews": [...] },
  "sentiment":  { "method": "llm", "avg_implied_rating": 3.45, ... },
  "credibility": { "trust_score": 56, "flagged": [...], ... }
}
```

### `POST /api/pipeline`

LLM 없이 도구 3종만 정해진 순서로 실행한다. API 키가 없거나 오프라인에서 시연할 때 쓴다.

---

## 프로젝트 구조

```
reviewagent/
├── app/
│   ├── main.py            FastAPI 엔드포인트
│   ├── container.py       의존성 조립 (LLM 클라이언트, 에이전트, 파이프라인)
│   ├── service.py         분석 방식 선택 (에이전트 / 파이프라인 폴백)
│   ├── agent.py           ReviewAgent: tool use 라운드트립
│   ├── pipeline.py        ReviewPipeline: LLM 없이 도구 3종 순차 실행
│   ├── llm.py             LlmClient 추상화와 Anthropic 구현
│   ├── report.py          오프라인 리포트 렌더링
│   ├── serialization.py   응답 직렬화
│   ├── registry.py        도구 레지스트리, AnalysisContext
│   ├── config.py          .env 로더
│   └── tools/
│       ├── __init__.py    도구 3종 등록 (description = 도구 선택 로직)
│       ├── classify.py    도구 1
│       ├── sentiment.py   도구 2
│       └── credibility.py 도구 3
├── web/index.html         단일 페이지 UI
├── tests/                 도구 단위 테스트, 가짜 LLM으로 돌리는 에이전트 테스트
└── docs/                  개발일지, 후기, 블로그 초고
```

### 에이전트가 도는 방식

```
사용자 입력
   ↓
Claude ── stop_reason: "tool_use" ──→ registry.call(도구명, ctx, args)
   ↑                                        ↓
   └────────── tool_result ─────────────────┘
   ↓ (stop_reason: "end_turn")
마크다운 리포트
```

핵심 설계는 **`AnalysisContext`**다. 도구 간에 리뷰 원문 전체를 JSON으로 주고받으면
토큰이 폭증하므로, 원문은 서버 메모리(`ctx`)에 두고 LLM에게는 요약 통계만 넘긴다.
자세한 이유는 [docs/DEVLOG.md](docs/DEVLOG.md) 참고.

---

## 테스트

```bash
pytest -v
```

23개 전부 API 키 없이 통과해야 한다. 별점 추출 형식, 리뷰 분리, 부정어 처리,
중복 탐지, 신뢰도 범위와 함께, 가짜 LLM 클라이언트로 에이전트 루프·폴백·모드 선택을 검증한다.

---

## 배포

### Render / Railway

`Start Command`에 아래를 넣고, 환경변수에 `ANTHROPIC_API_KEY`를 등록한다.

```bash
uvicorn app.main:app --host 0.0.0.0 --port $PORT
```

### Docker

```dockerfile
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
```

---

## 트러블슈팅

### 서버는 뜨는데 결과가 항상 "사전 기반 모드"로 나온다

`/health`를 열어 `llm_enabled`를 확인한다. `false`면 키를 못 읽은 것이다.

- `.env`가 `.env.example`이 아니라 `.env`라는 이름인지 확인
- `.env` 위치는 프로젝트 루트 (`app/` 안이 아님)
- 키 값에 따옴표나 뒤쪽 공백이 붙어 있지 않은지 확인

### 리뷰가 한 건으로만 잡힌다

리뷰 사이 구분이 없는 경우다. `classify_reviews`는 빈 줄 → 줄바꿈 순으로 분리를 시도하므로,
붙여넣을 때 리뷰마다 줄을 바꿔야 한다. 쇼핑몰에서 드래그 복사하면 보통 자동으로 줄이 나뉜다.

### 별점이 전부 `null`로 나온다

본문에 별점 표기가 없으면 괴리를 계산할 수 없다. `rating_coverage`가 0이면
감성 분석과 중복 탐지는 되지만 `overall_gap`은 "계산 불가"로 표시된다.
쇼핑몰에서 별점까지 같이 복사하거나, 리뷰 앞에 `★★★★★`를 직접 붙여넣으면 된다.

### `ModuleNotFoundError: No module named 'app'`

프로젝트 루트가 아닌 곳에서 uvicorn을 실행한 경우다. `app/` 디렉터리가 보이는 위치에서 실행한다.

### 사전 기반 모드에서 멀쩡한 호평이 "괴리"로 잡힌다

한국어 활용형(빨라요/느려요)을 사전이 다 잡지 못해 생기는 문제다.
그래서 사전 모드는 괴리 판정 기준을 1.5가 아닌 2.0으로 완화해 두었다
(`agent.py`의 `run_pipeline`). 그래도 오차가 있으므로 가능하면 API 키를 넣고 쓰는 편이 좋다.

### 리뷰가 너무 많아 요청이 느리다

`MAX_REVIEWS`(기본 200)를 넘으면 잘라낸다. 중복 탐지가 O(n²)이라 500건을 넘기면
체감할 정도로 느려진다. `.env`에서 조정할 수 있다.

---

## 한계

- 별점 표기가 없는 리뷰 뭉치에서는 괴리 분석이 불가능하다.
- 리뷰가 5건 미만이면 통계적으로 의미 있는 신뢰도가 나오지 않는다.
- 이 도구는 "패턴상 의심스럽다"까지만 말한다. 특정 리뷰가 조작이라고 단정하지 않는다.
- 반어법("참 좋네요 두 번 고장나서")은 사전 모드에서 반대로 잡힌다. LLM 모드에서는 대체로 잡힌다.

---

## 라이선스

MIT
