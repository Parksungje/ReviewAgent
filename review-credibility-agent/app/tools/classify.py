"""도구 1: 리뷰 텍스트 분류 도구.

붙여넣은 리뷰 덩어리를 개별 리뷰로 쪼개고, 별점을 뽑아내고,
어떤 속성(배송/품질/가격...)을 말하는 리뷰인지 태그를 단다.

LLM을 쓰지 않는 순수 파이썬 함수다. 이유는 DEVLOG.md 참고.
"""

from __future__ import annotations

import re
import unicodedata

# ---------------------------------------------------------------- 별점 추출

_FILLED_STARS = "★☆✩✪✫✯⭐"

_RATING_PATTERNS = [
    # "★★★★☆" 또는 "⭐⭐⭐⭐⭐"
    (re.compile(r"[★⭐]{1,5}[☆]{0,5}"), "stars"),
    # "별점 4.5", "평점: 5", "5점"
    (re.compile(r"(?:별점|평점|점수)\s*[:：]?\s*([0-5](?:\.\d)?)"), "labeled"),
    (re.compile(r"([0-5](?:\.\d)?)\s*점"), "jeom"),
    # "4/5", "4.0 / 5"
    (re.compile(r"([0-5](?:\.\d)?)\s*/\s*5"), "fraction"),
]


def extract_rating(text: str) -> float | None:
    """리뷰 한 건에서 별점을 추출한다. 못 찾으면 None."""
    for pattern, kind in _RATING_PATTERNS:
        m = pattern.search(text)
        if not m:
            continue
        if kind == "stars":
            filled = sum(1 for ch in m.group(0) if ch in "★⭐")
            if 1 <= filled <= 5:
                return float(filled)
            continue
        try:
            value = float(m.group(1))
        except (ValueError, IndexError):
            continue
        if 0 <= value <= 5:
            return value
    return None


def strip_rating_markup(text: str) -> str:
    """본문에서 별점 표기를 제거해 순수 문장만 남긴다."""
    cleaned = re.sub(r"[★☆⭐]+", " ", text)
    cleaned = re.sub(r"(?:별점|평점|점수)\s*[:：]?\s*[0-5](?:\.\d)?", " ", cleaned)
    cleaned = re.sub(r"[0-5](?:\.\d)?\s*/\s*5", " ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


# ------------------------------------------------------------- 리뷰 분리

# 쇼핑몰에서 복사하면 리뷰 사이에 빈 줄이 들어가거나, 줄마다 하나씩 붙는다.
# 두 경우를 모두 처리한다.
_BLANK_LINE = re.compile(r"\n\s*\n+")
_LIST_MARKER = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+")


def split_reviews(raw_text: str) -> list[str]:
    """붙여넣은 텍스트를 개별 리뷰 목록으로 분리한다."""
    text = unicodedata.normalize("NFKC", raw_text or "").replace("\r\n", "\n")

    # 1순위: 빈 줄로 구분된 경우
    chunks = [c.strip() for c in _BLANK_LINE.split(text) if c.strip()]

    # 빈 줄이 없어서 한 덩어리로 나왔다면 줄 단위로 다시 시도
    if len(chunks) <= 1:
        lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
        if len(lines) > 1:
            chunks = lines

    cleaned: list[str] = []
    for chunk in chunks:
        chunk = _LIST_MARKER.sub("", chunk).strip()
        if chunk:
            cleaned.append(chunk)
    return cleaned


# ------------------------------------------------------------- 속성 태깅

ASPECT_KEYWORDS: dict[str, tuple[str, ...]] = {
    "배송": ("배송", "택배", "도착", "발송", "당일", "총알", "포장", "박스", "출고"),
    "품질": ("품질", "퀄리티", "튼튼", "마감", "재질", "내구", "불량", "하자", "고장", "성능"),
    "가격": ("가격", "가성비", "저렴", "비싸", "할인", "돈값", "값싸", "혜자", "창렬"),
    "디자인": ("디자인", "색상", "색깔", "이쁘", "예쁘", "무난", "고급", "모양", "핏"),
    "사이즈": ("사이즈", "크기", "size", "사이즈감", "작아", "커요", "넉넉", "딱맞"),
    "사용성": ("사용", "편하", "불편", "간편", "조작", "작동", "무겁", "가볍", "소음"),
    "고객응대": ("판매자", "사장님", "문의", "cs", "상담", "교환", "환불", "as", "친절"),
}

# 제품 자체와 무관한 속성(= 이것만 언급하면 제품 리뷰로서 정보가 없음)
NON_PRODUCT_ASPECTS = frozenset({"배송", "고객응대"})


def detect_aspects(text: str) -> list[str]:
    """리뷰 본문에서 언급된 속성을 찾아낸다."""
    lowered = text.lower()
    found = [
        aspect
        for aspect, keywords in ASPECT_KEYWORDS.items()
        if any(kw in lowered for kw in keywords)
    ]
    return found


# ------------------------------------------------------------ 도구 본체


def classify_reviews(raw_text: str, min_length: int = 1) -> dict:
    """리뷰 덩어리를 구조화된 목록으로 변환한다.

    Returns:
        {
          "count": int,
          "reviews": [{"id", "text", "body", "rating", "aspects", "length"}...],
          "avg_rating": float | None,
          "rating_coverage": float,   # 별점이 붙어 있던 리뷰 비율
          "rating_histogram": {"5": 12, "4": 3, ...}
        }
    """
    chunks = split_reviews(raw_text)
    reviews = []
    for idx, chunk in enumerate(chunks, start=1):
        body = strip_rating_markup(chunk)
        if len(body) < min_length:
            continue
        reviews.append(
            {
                "id": idx,
                "text": chunk,
                "body": body,
                "rating": extract_rating(chunk),
                "aspects": detect_aspects(body),
                "length": len(body),
            }
        )

    rated = [r["rating"] for r in reviews if r["rating"] is not None]
    histogram: dict[str, int] = {}
    for value in rated:
        key = str(int(value)) if float(value).is_integer() else str(value)
        histogram[key] = histogram.get(key, 0) + 1

    return {
        "count": len(reviews),
        "reviews": reviews,
        "avg_rating": round(sum(rated) / len(rated), 2) if rated else None,
        "rating_coverage": round(len(rated) / len(reviews), 2) if reviews else 0.0,
        "rating_histogram": dict(sorted(histogram.items(), reverse=True)),
    }
