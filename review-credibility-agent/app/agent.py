"""에이전트 본체.

Claude에게 도구 3개를 쥐여주고, 모델이 스스로 순서를 정해 호출하게 한다.
stop_reason이 "tool_use"인 동안 루프를 돌면서 도구를 실행하고 tool_result를
돌려주는, 표준적인 tool use 라운드트립이다.

API 키가 없으면 run_pipeline()으로 내려간다. 이 경우 도구 호출 순서는
코드가 고정하므로 '에이전트'는 아니지만, 도구 3종의 동작은 그대로 확인할 수 있다.
"""

from __future__ import annotations

import logging

from app.config import settings
from app.registry import AnalysisContext
from app.tools import registry  # noqa: F401  (임포트 시 도구가 등록된다)

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """너는 쇼핑몰 리뷰를 검증하는 분석 에이전트다.

사용자가 리뷰 뭉치를 붙여넣으면, 등록된 도구를 사용해 분석하고
한국어 리포트를 작성한다. 도구 없이 네 감으로 판단하지 마라.

작업 순서:
1. classify_reviews로 리뷰를 분리한다.
2. score_sentiment로 감성을 채점한다.
3. detect_rating_gap으로 별점 괴리를 탐지한다.
도구가 "먼저 호출하세요"라는 오류를 돌려주면 그 도구를 먼저 부른 뒤 재시도한다.

리포트 형식(마크다운, 이 순서 그대로):

## 한 줄 요약
신뢰도 점수와 결론을 한 문장으로.

## 별점 vs 실제 내용
표시 평균 별점과 본문 환산 별점을 나란히 놓고 차이를 설명한다.

## 장점
리뷰에서 반복적으로 언급된 장점을 구체적으로. 근거가 된 표현을 함께 적는다.

## 단점
같은 방식으로 단점을. 단점이 거의 없다면 그 사실 자체가 의심 신호일 수 있음을 짚는다.

## 걸러야 할 리뷰
detect_rating_gap이 잡아낸 의심 리뷰를 최대 5건, 왜 의심스러운지와 함께.

## 구매 판단 조언
이 리뷰들을 근거로 사도 되는지, 무엇을 더 확인해야 하는지.

규칙:
- 도구가 준 숫자를 그대로 쓴다. 지어내지 않는다.
- 리뷰가 5건 미만이면 표본이 작아 결론이 불안정하다고 명시한다.
- 특정 리뷰 작성자를 조작범으로 단정하지 않는다. "패턴상 의심스럽다"까지만 말한다.
"""


def run_agent(raw_text: str, max_turns: int | None = None) -> dict:
    """Claude가 도구를 선택하며 분석을 수행한다."""
    if not settings.llm_enabled:
        return run_pipeline(raw_text, reason="ANTHROPIC_API_KEY가 설정되지 않았습니다")

    try:
        import anthropic
    except ImportError:
        return run_pipeline(raw_text, reason="anthropic 패키지가 설치되지 않았습니다")

    ctx = AnalysisContext(raw_text=raw_text[: settings.max_chars])
    client = anthropic.Anthropic(api_key=settings.api_key)
    tools = registry.schemas()

    messages: list[dict] = [
        {
            "role": "user",
            "content": (
                "아래 리뷰들을 분석해줘. 리뷰 원문은 서버가 이미 들고 있으니 "
                "도구를 호출해서 읽으면 된다.\n\n"
                f"(총 {len(ctx.raw_text)}자)"
            ),
        }
    ]

    turns = max_turns or settings.max_agent_turns
    report = ""

    for turn in range(turns):
        try:
            response = client.messages.create(
                model=settings.model,
                max_tokens=4096,
                system=SYSTEM_PROMPT,
                tools=tools,
                tool_choice={"type": "auto", "disable_parallel_tool_use": True},
                messages=messages,
            )
        except Exception as exc:  # noqa: BLE001
            logger.exception("Claude 호출 실패")
            return run_pipeline(raw_text, reason=f"API 호출 실패: {exc}")

        messages.append({"role": "assistant", "content": response.content})

        if response.stop_reason != "tool_use":
            report = "".join(b.text for b in response.content if b.type == "text")
            break

        tool_results = []
        for block in response.content:
            if block.type != "tool_use":
                continue
            logger.info("[turn %s] 도구 호출: %s %s", turn, block.name, block.input)
            result = registry.call(block.name, ctx, dict(block.input or {}))
            tool_results.append(
                {
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": _jsonify(result),
                    **({"is_error": True} if "error" in result else {}),
                }
            )
        messages.append({"role": "user", "content": tool_results})
    else:
        logger.warning("최대 턴(%s) 도달", turns)
        report = "분석이 제한 턴 수 안에 끝나지 않았습니다. 아래 도구 결과를 참고하세요."

    return {
        "mode": "agent",
        "model": settings.model,
        "report": report,
        "trace": ctx.trace,
        "classified": _public(ctx.classified),
        "sentiment": ctx.sentiment,
        "credibility": ctx.credibility,
    }


def run_pipeline(raw_text: str, reason: str = "") -> dict:
    """LLM 없이 도구 3종을 정해진 순서로 실행한다 (폴백 / 오프라인 데모)."""
    from app.tools.classify import classify_reviews
    from app.tools.credibility import detect_rating_gap
    from app.tools.sentiment import score_sentiment

    ctx = AnalysisContext(raw_text=raw_text[: settings.max_chars])
    ctx.classified = classify_reviews(ctx.raw_text)
    ctx.classified["reviews"] = ctx.classified["reviews"][: settings.max_reviews]
    ctx.classified["count"] = len(ctx.classified["reviews"])
    ctx.log("classify_reviews", {}, f"리뷰 {ctx.classified['count']}건 분리")

    ctx.sentiment = score_sentiment(ctx.classified["reviews"], method="lexicon")
    ctx.log("score_sentiment", {"method": "lexicon"}, "사전 기반 채점")

    # 사전 방식은 문맥을 못 읽어 감성을 실제보다 낮게 매기는 경향이 있다.
    # 같은 기준(1.5)을 쓰면 멀쩡한 호평까지 괴리로 잡히므로 2.0으로 완화한다.
    ctx.credibility = detect_rating_gap(ctx.classified, ctx.sentiment, gap_threshold=2.0)
    ctx.log("detect_rating_gap", {}, f"신뢰도 {ctx.credibility['trust_score']}점")

    return {
        "mode": "pipeline",
        "model": None,
        "fallback_reason": reason,
        "report": _render_offline_report(ctx),
        "trace": ctx.trace,
        "classified": _public(ctx.classified),
        "sentiment": ctx.sentiment,
        "credibility": ctx.credibility,
    }


def _render_offline_report(ctx: AnalysisContext) -> str:
    """LLM 없이 만드는 최소한의 리포트."""
    c, s, cr = ctx.classified, ctx.sentiment, ctx.credibility
    lines = [
        "## 한 줄 요약",
        f"리뷰 {cr['total_reviews']}건 분석, 신뢰도 {cr['trust_score']}점. {cr['verdict']}.",
        "",
        "## 별점 vs 실제 내용",
        f"- 표시 평균 별점: {cr['claimed_avg_rating'] if cr['claimed_avg_rating'] is not None else '별점 정보 없음'}",
        f"- 본문 환산 별점: {cr['implied_avg_rating']}",
        f"- 차이: {cr['overall_gap'] if cr['overall_gap'] is not None else '계산 불가'}",
        "",
        "## 감성 분포",
        f"긍정 {s['distribution']['긍정']} / 중립 {s['distribution']['중립']} / 부정 {s['distribution']['부정']}",
    ]
    if s.get("top_pros"):
        lines += ["", "## 장점 (사전 매칭 기준)",
                  ", ".join(f"{w}({n})" for w, n in s["top_pros"])]
    if s.get("top_cons"):
        lines += ["", "## 단점 (사전 매칭 기준)",
                  ", ".join(f"{w}({n})" for w, n in s["top_cons"])]

    # 의심 리뷰 목록은 화면이 따로 카드로 렌더링하므로 여기서는 건수만 적는다.
    lines += ["", "## 걸러야 할 리뷰",
              f"{cr['flagged_count']}건이 걸렸습니다. 아래 목록에서 확인하세요."
              if cr["flagged"] else "특별히 걸러낼 리뷰는 없습니다."]

    lines += [
        "",
        "> API 키 없이 사전 기반으로 분석한 결과입니다. "
        "문맥을 읽지 못하므로 반어법·비교 문장에서 오차가 큽니다.",
    ]
    return "\n".join(lines)


def _jsonify(obj) -> str:
    import json

    return json.dumps(obj, ensure_ascii=False, default=str)


def _public(classified: dict | None) -> dict | None:
    """응답에서 리뷰 원문 전체를 빼고 요약만 남긴다."""
    if not classified:
        return None
    return {
        "count": classified["count"],
        "avg_rating": classified["avg_rating"],
        "rating_coverage": classified["rating_coverage"],
        "rating_histogram": classified["rating_histogram"],
        "reviews": [
            {
                "id": r["id"],
                "rating": r["rating"],
                "aspects": r["aspects"],
                "excerpt": r["body"][:80],
            }
            for r in classified["reviews"]
        ],
    }
