"""API 응답용 직렬화."""

from __future__ import annotations

import json


def to_json(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)


def public_classified(classified: dict | None) -> dict | None:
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


def analysis_result(ctx, mode: str, report: str, **extra) -> dict:
    return {
        "mode": mode,
        **extra,
        "report": report,
        "trace": ctx.trace,
        "classified": public_classified(ctx.classified),
        "sentiment": ctx.sentiment,
        "credibility": ctx.credibility,
    }
