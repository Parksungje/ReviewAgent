"""LLM 없이 도구 3종을 정해진 순서로 실행하는 파이프라인 (폴백 / 오프라인 데모)."""

from __future__ import annotations

from app.config import Settings
from app.registry import AnalysisContext
from app.report import render_offline_report
from app.serialization import analysis_result
from app.tools.classify import classify_reviews
from app.tools.credibility import detect_rating_gap
from app.tools.sentiment import score_sentiment

LEXICON_GAP_THRESHOLD = 2.0


class ReviewPipeline:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def run(self, raw_text: str, reason: str = "") -> dict:
        ctx = AnalysisContext(raw_text=raw_text[: self._settings.max_chars])

        ctx.classified = classify_reviews(ctx.raw_text)
        ctx.classified["reviews"] = ctx.classified["reviews"][: self._settings.max_reviews]
        ctx.classified["count"] = len(ctx.classified["reviews"])
        ctx.log("classify_reviews", {}, f"리뷰 {ctx.classified['count']}건 분리")

        ctx.sentiment = score_sentiment(ctx.classified["reviews"], method="lexicon")
        ctx.log("score_sentiment", {"method": "lexicon"}, "사전 기반 채점")

        # 사전 방식은 문맥을 못 읽어 감성을 실제보다 낮게 매기는 경향이 있다.
        # 같은 기준(1.5)을 쓰면 멀쩡한 호평까지 괴리로 잡히므로 2.0으로 완화한다.
        ctx.credibility = detect_rating_gap(
            ctx.classified, ctx.sentiment, gap_threshold=LEXICON_GAP_THRESHOLD
        )
        ctx.log("detect_rating_gap", {}, f"신뢰도 {ctx.credibility['trust_score']}점")

        return analysis_result(
            ctx, "pipeline", render_offline_report(ctx), model=None, fallback_reason=reason
        )
