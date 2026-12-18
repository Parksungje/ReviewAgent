"""도구 3: 과장 리뷰(별점 괴리) 탐지 도구.

도구 1의 구조화 결과와 도구 2의 감성 점수를 맞대어
"별 5개인데 내용은 별 5개가 아닌" 리뷰를 잡아낸다.

탐지 신호는 6가지다. 각각 가중치가 있고, 합산해서 리뷰별 위험도와
상품 전체의 신뢰도 점수(0~100)를 만든다.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher

from app.tools.classify import NON_PRODUCT_ASPECTS

# 내용 없이 칭찬만 하는 상투어
EMPTY_PRAISE = (
    "좋아요", "좋습니다", "최고", "굿", "굿굿", "짱", "강추", "추천합니다",
    "만족합니다", "잘쓸게요", "잘 쓸게요", "감사합니다", "좋네요", "괜찮아요",
    "빠른배송", "빠른 배송", "감사해요", "잘받았어요", "잘 받았어요",
)

SELLER_PRAISE = ("사장님", "판매자", "친절하", "서비스 좋", "사은품", "선물 주")

# 각 신호의 감점 가중치.
# 기준: "이 리뷰 하나만 보고 구매를 결정할 수 있는가"를 얼마나 깎는가.
# 별점 괴리와 복붙 중복은 그 리뷰를 사실상 못 쓰게 만들므로 가장 무겁다.
WEIGHTS = {
    "rating_gap": 45,
    "duplicate": 45,
    "empty_praise": 40,
    "non_product_only": 30,
    "too_short_max_rating": 25,
    "seller_focused": 25,
}

# 리뷰 한 건이 받을 수 있는 최대 감점 (신호가 3개 겹쳐도 100을 넘지 않는다)
MAX_PENALTY = 100

SIGNAL_LABELS = {
    "rating_gap": "별점과 본문 감성이 어긋남",
    "empty_praise": "구체적 내용 없이 칭찬만 함",
    "non_product_only": "제품 얘기 없이 배송·응대만 언급",
    "duplicate": "다른 리뷰와 문장이 거의 동일함",
    "too_short_max_rating": "만점인데 본문이 지나치게 짧음",
    "seller_focused": "제품이 아니라 판매자를 칭찬함",
}


def _normalize(text: str) -> str:
    return re.sub(r"[^가-힣a-z0-9]", "", text.lower())


def _find_duplicate_clusters(reviews: list[dict], threshold: float = 0.85) -> list[list[int]]:
    """거의 같은 문장인 리뷰들을 묶는다.

    리뷰 수가 많지 않다고 가정하고 O(n^2) 비교를 쓴다.
    200건 기준 약 2만 회 비교로, 체감 지연은 없다.
    """
    normalized = {r["id"]: _normalize(r["body"]) for r in reviews}
    ids = [r["id"] for r in reviews if len(normalized[r["id"]]) >= 6]

    parent = {i: i for i in ids}

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for i, a in enumerate(ids):
        for b in ids[i + 1 :]:
            ta, tb = normalized[a], normalized[b]
            # 길이 차가 크면 비교할 필요 없음 (가지치기)
            if min(len(ta), len(tb)) / max(len(ta), len(tb)) < 0.6:
                continue
            if SequenceMatcher(None, ta, tb).ratio() >= threshold:
                union(a, b)

    clusters: dict[int, list[int]] = {}
    for i in ids:
        clusters.setdefault(find(i), []).append(i)
    return [sorted(group) for group in clusters.values() if len(group) > 1]


def _is_empty_praise(body: str) -> bool:
    stripped = _normalize(body)
    if len(stripped) > 25:
        return False
    return any(_normalize(p) in stripped for p in EMPTY_PRAISE)


def detect_rating_gap(
    classified: dict,
    sentiment: dict,
    gap_threshold: float = 1.5,
    duplicate_threshold: float = 0.85,
) -> dict:
    """별점과 본문의 괴리를 탐지하고 신뢰도 리포트를 만든다.

    Args:
        classified: classify_reviews 결과
        sentiment: score_sentiment 결과
        gap_threshold: 별점 - 본문환산별점 차이가 이 값 이상이면 괴리로 본다
        duplicate_threshold: 중복 판정 유사도 기준 (0~1)
    """
    reviews = classified.get("reviews", [])
    scores = {s["id"]: s for s in sentiment.get("scores", [])}

    duplicate_clusters = _find_duplicate_clusters(reviews, duplicate_threshold)
    duplicated_ids = {rid for cluster in duplicate_clusters for rid in cluster}

    flagged: list[dict] = []
    gaps: list[float] = []

    for review in reviews:
        rid = review["id"]
        score = scores.get(rid)
        signals: list[str] = []

        rating = review.get("rating")
        implied = score["implied_rating"] if score else None

        if rating is not None and implied is not None:
            gap = rating - implied
            gaps.append(gap)
            # 별점이 본문보다 후한 경우만 '과장'으로 본다
            if gap >= gap_threshold:
                signals.append("rating_gap")
        else:
            gap = None

        if _is_empty_praise(review["body"]):
            signals.append("empty_praise")

        aspects = set(review.get("aspects") or [])
        if aspects and aspects.issubset(NON_PRODUCT_ASPECTS):
            signals.append("non_product_only")

        if rid in duplicated_ids:
            signals.append("duplicate")

        if rating is not None and rating >= 5 and review["length"] < 15:
            signals.append("too_short_max_rating")

        if any(kw in review["body"] for kw in SELLER_PRAISE) and not (
            aspects - NON_PRODUCT_ASPECTS
        ):
            signals.append("seller_focused")

        if not signals:
            continue

        # 괴리 감점은 폭에 비례한다. 기준선을 겨우 넘긴 1.5점 차이와
        # 5점을 줘놓고 "최악"이라 쓴 4점 차이를 같게 매기면 위험도가 무의미해진다.
        penalty = 0
        for s in signals:
            if s == "rating_gap" and gap is not None:
                scale = min(2.0, gap / gap_threshold)
                penalty += round(WEIGHTS[s] * scale)
            else:
                penalty += WEIGHTS[s]
        penalty = min(MAX_PENALTY, penalty)
        risk = "높음" if penalty >= 70 else "중간" if penalty >= 40 else "낮음"

        flagged.append(
            {
                "id": rid,
                "excerpt": review["body"][:60],
                "rating": rating,
                "implied_rating": implied,
                "gap": round(gap, 2) if gap is not None else None,
                "signals": signals,
                "reasons": [SIGNAL_LABELS[s] for s in signals],
                "penalty": penalty,
                "risk": risk,
            }
        )

    flagged.sort(key=lambda f: -f["penalty"])

    total = len(reviews) or 1
    # 리뷰 한 건의 신뢰도 = 100 - 감점. 상품 전체 신뢰도는 그 평균이다.
    # 플래그가 없는 리뷰는 감점 0이므로 100으로 계산된다.
    raw_penalty = sum(f["penalty"] for f in flagged) / total
    trust_score = max(0, min(100, round(100 - raw_penalty)))

    claimed = classified.get("avg_rating")
    implied_avg = sentiment.get("avg_implied_rating")
    overall_gap = (
        round(claimed - implied_avg, 2)
        if claimed is not None and implied_avg is not None
        else None
    )

    signal_counts: dict[str, int] = {}
    for f in flagged:
        for s in f["signals"]:
            signal_counts[s] = signal_counts.get(s, 0) + 1

    return {
        "claimed_avg_rating": claimed,
        "implied_avg_rating": implied_avg,
        "overall_gap": overall_gap,
        "trust_score": trust_score,
        "verdict": _verdict(trust_score, overall_gap),
        "total_reviews": len(reviews),
        "flagged_count": len(flagged),
        "flagged_ratio": round(len(flagged) / total, 2),
        "flagged": flagged[:30],
        "duplicate_clusters": duplicate_clusters,
        "signal_counts": {SIGNAL_LABELS[k]: v for k, v in signal_counts.items()},
    }


def _verdict(trust_score: int, overall_gap: float | None) -> str:
    if trust_score >= 80:
        base = "리뷰 전반이 신뢰할 만합니다"
    elif trust_score >= 60:
        base = "대체로 참고할 만하지만 걸러야 할 리뷰가 섞여 있습니다"
    elif trust_score >= 40:
        base = "과장·형식적 리뷰 비중이 높습니다"
    else:
        base = "리뷰를 구매 판단 근거로 삼기 어렵습니다"

    if overall_gap is not None and overall_gap >= 0.7:
        base += f". 평균 별점이 본문 내용보다 {overall_gap}점 후하게 매겨져 있습니다"
    return base
