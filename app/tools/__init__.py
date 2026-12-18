"""도구 3종을 레지스트리에 등록한다.

여기서 LLM에게 보여줄 description과 input_schema를 정의한다.
description 문구가 곧 도구 선택 로직이다. 모델은 이 설명만 보고
어떤 도구를 언제 부를지 결정한다.
"""

from __future__ import annotations

from app.config import settings
from app.registry import AnalysisContext, registry
from app.tools.classify import classify_reviews
from app.tools.credibility import detect_rating_gap
from app.tools.sentiment import score_sentiment


@registry.tool(
    name="classify_reviews",
    description=(
        "사용자가 붙여넣은 리뷰 덩어리를 개별 리뷰로 분리하고, 각 리뷰에서 별점을 "
        "추출하고, 어떤 속성(배송/품질/가격/디자인/사이즈/사용성/고객응대)을 "
        "언급했는지 태깅한다. 분석의 첫 단계이며 다른 도구들이 이 결과에 의존하므로 "
        "반드시 가장 먼저 호출해야 한다."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "min_length": {
                "type": "integer",
                "description": "이 글자 수 미만인 조각은 리뷰가 아닌 잡음으로 버린다. 기본 1. "
                               "한 글자 리뷰도 분석 대상에 포함하려면 1로 둔다.",
                "default": 1,
            }
        },
        "required": [],
    },
)
def _classify(ctx: AnalysisContext, min_length: int = 1) -> dict:
    result = classify_reviews(ctx.raw_text, min_length=min_length)

    if result["count"] > settings.max_reviews:
        result["reviews"] = result["reviews"][: settings.max_reviews]
        result["count"] = len(result["reviews"])
        result["truncated"] = True

    ctx.classified = result
    ctx.log("classify_reviews", {"min_length": min_length},
            f"리뷰 {result['count']}건 분리, 별점 보유율 {result['rating_coverage']}")

    # LLM에게는 요약만 돌려준다. 본문 전체를 넘기면 토큰이 폭증한다.
    return {
        "count": result["count"],
        "avg_rating": result["avg_rating"],
        "rating_coverage": result["rating_coverage"],
        "rating_histogram": result["rating_histogram"],
        "sample": [
            {"id": r["id"], "rating": r["rating"], "aspects": r["aspects"],
             "excerpt": r["body"][:40]}
            for r in result["reviews"][:5]
        ],
        "note": "전체 본문은 서버가 보관 중이다. 다음은 score_sentiment를 호출하라.",
    }


@registry.tool(
    name="score_sentiment",
    description=(
        "분리된 리뷰들의 감성을 채점한다. 리뷰별로 감성 점수(-1~1), 본문만 보고 환산한 "
        "별점(implied_rating), 장점/단점, 내용 구체성을 매긴다. "
        "classify_reviews를 먼저 호출한 뒤에만 사용할 수 있다."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "method": {
                "type": "string",
                "enum": ["auto", "llm", "lexicon"],
                "description": (
                    "auto는 LLM 채점을 시도하고 실패 시 사전 방식으로 내려간다. "
                    "lexicon은 API 호출 없이 한국어 감성 사전만 쓴다."
                ),
                "default": "auto",
            }
        },
        "required": [],
    },
)
def _sentiment(ctx: AnalysisContext, method: str = "auto") -> dict:
    if ctx.classified is None:
        return {
            "error": "아직 리뷰가 분리되지 않았습니다. classify_reviews를 먼저 호출하세요."
        }

    result = score_sentiment(ctx.classified["reviews"], method=method, llm=ctx.llm)
    ctx.sentiment = result
    ctx.log("score_sentiment", {"method": method},
            f"{result['method']} 방식으로 채점, 평균 환산별점 {result['avg_implied_rating']}")

    return {
        "method": result["method"],
        "avg_score": result["avg_score"],
        "avg_implied_rating": result["avg_implied_rating"],
        "distribution": result["distribution"],
        "top_pros": result["top_pros"],
        "top_cons": result["top_cons"],
        "note": "리뷰별 상세 점수는 서버가 보관 중이다. 다음은 detect_rating_gap을 호출하라.",
    }


@registry.tool(
    name="detect_rating_gap",
    description=(
        "별점과 본문 내용의 괴리를 탐지해 과장·형식적 리뷰를 찾아낸다. "
        "별점 괴리, 알맹이 없는 칭찬, 제품 대신 배송·판매자만 언급, 문장 중복, "
        "만점인데 너무 짧은 리뷰 등 6가지 신호를 본다. "
        "상품 전체의 신뢰도 점수(0~100)와 의심 리뷰 목록을 돌려준다. "
        "classify_reviews와 score_sentiment를 모두 호출한 뒤에 사용한다."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "gap_threshold": {
                "type": "number",
                "description": "별점이 본문 환산 별점보다 이만큼 높으면 괴리로 판정. 기본 1.5.",
                "default": 1.5,
            },
            "duplicate_threshold": {
                "type": "number",
                "description": "리뷰 간 문자열 유사도가 이 값 이상이면 중복으로 본다(0~1). 기본 0.85.",
                "default": 0.85,
            },
        },
        "required": [],
    },
)
def _credibility(
    ctx: AnalysisContext,
    gap_threshold: float = 1.5,
    duplicate_threshold: float = 0.85,
) -> dict:
    if ctx.classified is None:
        return {"error": "classify_reviews를 먼저 호출하세요."}
    if ctx.sentiment is None:
        return {"error": "score_sentiment를 먼저 호출하세요."}

    result = detect_rating_gap(
        ctx.classified,
        ctx.sentiment,
        gap_threshold=gap_threshold,
        duplicate_threshold=duplicate_threshold,
    )
    ctx.credibility = result
    ctx.log(
        "detect_rating_gap",
        {"gap_threshold": gap_threshold, "duplicate_threshold": duplicate_threshold},
        f"신뢰도 {result['trust_score']}점, 의심 리뷰 {result['flagged_count']}건",
    )
    return result


__all__ = ["registry", "AnalysisContext"]
