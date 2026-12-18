"""LLM 없이 만드는 오프라인 리포트."""

from __future__ import annotations

from app.registry import AnalysisContext


def render_offline_report(ctx: AnalysisContext) -> str:
    """LLM 없이 만드는 최소한의 리포트."""
    s, cr = ctx.sentiment, ctx.credibility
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
