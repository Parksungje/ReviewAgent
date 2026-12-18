"""도구 2: 감성 점수화 도구.

리뷰 본문만 보고 "이 사람은 몇 점을 줬어야 하는가"(implied_rating)를 계산한다.
도구 3이 실제 별점과 이 값을 비교해 괴리를 잡아내므로, 이 도구의 정확도가
전체 결과의 품질을 결정한다.

두 가지 방식을 지원한다.
  - llm     : Claude에게 JSON만 뱉도록 시켜 점수를 받는다 (기본, 정확도 높음)
  - lexicon : 한국어 감성 사전 기반 규칙 점수 (API 키 없어도 동작, 오프라인 데모용)

LLM 호출이 실패하면 자동으로 lexicon으로 내려간다. 채점용 시연 도중
네트워크가 끊겨도 서버가 죽지 않게 하려는 의도다.
"""

from __future__ import annotations

import json
import logging
import re

from app.config import settings

logger = logging.getLogger(__name__)

# ------------------------------------------------------- 한국어 감성 사전

POSITIVE_WORDS: dict[str, float] = {
    "좋": 1.0, "만족": 1.2, "최고": 1.3, "훌륭": 1.2, "괜찮": 0.7,
    "예쁘": 1.0, "이쁘": 1.0, "튼튼": 1.0, "빠르": 0.8, "편하": 1.0,
    "가성비": 1.0, "추천": 1.2, "강추": 1.4, "굿": 0.8, "짱": 1.0,
    "부드럽": 0.8, "선명": 0.8, "깔끔": 0.9, "친절": 0.7, "감사": 0.6,
    "재구매": 1.3, "잘": 0.5, "대박": 1.1, "완벽": 1.3, "합리적": 0.9,
    # 활용형 보강: 형태소 분석기를 쓰지 않으므로 자주 쓰이는 꼴을 직접 넣는다
    "빨라": 0.8, "빨랐": 0.8, "꼼꼼": 0.9, "가벼": 0.4, "부드러": 0.8,
    "마음에 들": 1.1, "잘 나": 0.7, "튼튼해": 1.0,
}

NEGATIVE_WORDS: dict[str, float] = {
    "별로": -1.2, "실망": -1.4, "불량": -1.8, "하자": -1.6, "최악": -2.0,
    "느리": -0.9, "불편": -1.1, "비싸": -0.8, "약하": -0.8, "구리": -1.3,
    "고장": -1.7, "안좋": -1.2, "허접": -1.5, "짜증": -1.4, "환불": -1.5,
    "교환": -1.0, "반품": -1.5, "후회": -1.6, "속았": -1.8, "쓰레기": -2.0,
    "냄새": -1.0, "찢어": -1.3, "깨졌": -1.6, "다름": -1.0, "아쉽": -0.9,
    "얇": -0.6, "떨어": -0.8, "망가": -1.6, "무겁": -0.5, "시끄럽": -1.0,
    # 활용형 보강
    "느려": -0.9, "무거워": -0.5, "불편해": -1.1, "아쉬": -0.9, "허술": -1.2,
}

# "안 좋다", "좋지 않다" 처럼 뒤집는 표현
NEGATORS = ("안 ", "안", "못 ", "못", "지 않", "지않", "지 못")


def _lexicon_score(text: str) -> tuple[float, list[str], list[str]]:
    """사전 기반 감성 점수(-1.0 ~ 1.0)와 근거 단어를 반환한다."""
    score = 0.0
    pros: list[str] = []
    cons: list[str] = []

    for word, weight in POSITIVE_WORDS.items():
        for m in re.finditer(re.escape(word), text):
            window = text[max(0, m.start() - 4) : m.start()]
            tail = text[m.end() : m.end() + 5]
            negated = any(n in window for n in NEGATORS[:4]) or any(
                n in tail for n in NEGATORS[4:]
            )
            if negated:
                score -= weight
                cons.append(word)
            else:
                score += weight
                pros.append(word)

    for word, weight in NEGATIVE_WORDS.items():
        if word in text:
            score += weight
            cons.append(word)

    # 감탄부호는 강조로 취급 (방향은 유지)
    if "!" in text and score != 0:
        score *= 1.1

    normalized = max(-1.0, min(1.0, score / 3.0))
    return round(normalized, 3), pros[:5], cons[:5]


def _to_implied_rating(score: float) -> float:
    """-1.0~1.0 감성 점수를 1.0~5.0 별점 환산."""
    return round(1.0 + (score + 1.0) * 2.0, 2)


def _polarity(score: float) -> str:
    if score >= 0.25:
        return "긍정"
    if score <= -0.25:
        return "부정"
    return "중립"


# --------------------------------------------------------- LLM 기반 채점

_LLM_SYSTEM = """너는 한국어 쇼핑몰 리뷰의 감성을 채점하는 분석기다.
각 리뷰에 대해 다음을 판단한다.

- score: -1.0(매우 부정) ~ 1.0(매우 긍정) 사이 실수
- implied_rating: 이 본문만 보고 매긴다면 몇 점인가 (1.0~5.0)
- pros: 본문에서 칭찬한 점 (없으면 빈 배열)
- cons: 본문에서 지적한 점 (없으면 빈 배열)
- specificity: 제품에 대한 구체적 정보가 얼마나 있는가 0.0~1.0
  ("좋아요 최고" = 0.0, "3주 써보니 배터리가 하루 반 간다" = 0.9)

반드시 아래 JSON 배열만 출력한다. 설명, 마크다운 코드펜스 금지.
[{"id": 1, "score": 0.8, "implied_rating": 4.5, "pros": ["..."], "cons": [], "specificity": 0.6}]
"""


def _strip_code_fence(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\n?", "", text)
        text = re.sub(r"\n?```$", "", text)
    return text.strip()


def _llm_score(reviews: list[dict]) -> list[dict] | None:
    """Claude에게 배치로 채점을 맡긴다. 실패하면 None."""
    if not settings.api_key:
        return None

    try:
        import anthropic
    except ImportError:  # pragma: no cover
        logger.warning("anthropic 패키지가 없어 lexicon으로 대체합니다.")
        return None

    payload = [{"id": r["id"], "text": r["body"][:600]} for r in reviews]

    try:
        client = anthropic.Anthropic(api_key=settings.api_key)
        response = client.messages.create(
            model=settings.model,
            max_tokens=4096,
            system=_LLM_SYSTEM,
            messages=[{"role": "user", "content": json.dumps(payload, ensure_ascii=False)}],
        )
        text = "".join(b.text for b in response.content if b.type == "text")
        parsed = json.loads(_strip_code_fence(text))
        if not isinstance(parsed, list):
            raise ValueError("배열이 아님")
        return parsed
    except Exception as exc:  # noqa: BLE001 - 어떤 실패든 폴백으로 간다
        logger.warning("LLM 감성 채점 실패(%s). lexicon으로 대체합니다.", exc)
        return None


# ------------------------------------------------------------ 도구 본체


def score_sentiment(reviews: list[dict], method: str = "auto") -> dict:
    """리뷰 목록에 감성 점수를 매긴다.

    Args:
        reviews: classify_reviews가 만든 리뷰 목록
        method: "auto"(LLM 우선) | "llm" | "lexicon"
    """
    if not reviews:
        return {"method": "none", "scores": [], "avg_score": 0.0, "avg_implied_rating": None}

    llm_result = None
    if method in ("auto", "llm"):
        llm_result = _llm_score(reviews)

    scores: list[dict] = []
    used = "lexicon"

    if llm_result:
        used = "llm"
        by_id = {int(item["id"]): item for item in llm_result if "id" in item}
        for review in reviews:
            item = by_id.get(review["id"])
            if item is None:
                score, pros, cons = _lexicon_score(review["body"])
                item = {
                    "score": score,
                    "implied_rating": _to_implied_rating(score),
                    "pros": pros,
                    "cons": cons,
                    "specificity": min(1.0, review["length"] / 80),
                }
            score = max(-1.0, min(1.0, float(item.get("score", 0.0))))
            scores.append(
                {
                    "id": review["id"],
                    "score": round(score, 3),
                    "polarity": _polarity(score),
                    "implied_rating": float(
                        item.get("implied_rating") or _to_implied_rating(score)
                    ),
                    "pros": list(item.get("pros") or [])[:5],
                    "cons": list(item.get("cons") or [])[:5],
                    "specificity": round(float(item.get("specificity", 0.5)), 2),
                }
            )
    else:
        for review in reviews:
            score, pros, cons = _lexicon_score(review["body"])
            scores.append(
                {
                    "id": review["id"],
                    "score": score,
                    "polarity": _polarity(score),
                    "implied_rating": _to_implied_rating(score),
                    "pros": pros,
                    "cons": cons,
                    # 사전 방식은 구체성을 모르므로 길이로 근사한다
                    "specificity": round(min(1.0, review["length"] / 80), 2),
                }
            )

    avg_score = sum(s["score"] for s in scores) / len(scores)
    avg_implied = sum(s["implied_rating"] for s in scores) / len(scores)

    # 상품 전체의 장단점 집계
    pros_count: dict[str, int] = {}
    cons_count: dict[str, int] = {}
    for s in scores:
        for p in s["pros"]:
            pros_count[p] = pros_count.get(p, 0) + 1
        for c in s["cons"]:
            cons_count[c] = cons_count.get(c, 0) + 1

    return {
        "method": used,
        "scores": scores,
        "avg_score": round(avg_score, 3),
        "avg_implied_rating": round(avg_implied, 2),
        "top_pros": sorted(pros_count.items(), key=lambda x: -x[1])[:8],
        "top_cons": sorted(cons_count.items(), key=lambda x: -x[1])[:8],
        "distribution": {
            "긍정": sum(1 for s in scores if s["polarity"] == "긍정"),
            "중립": sum(1 for s in scores if s["polarity"] == "중립"),
            "부정": sum(1 for s in scores if s["polarity"] == "부정"),
        },
    }
