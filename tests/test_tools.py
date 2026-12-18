"""도구 3종 단위 테스트.

실행: pytest -v
API 키가 없어도 전부 통과해야 한다 (lexicon 모드로 검증).
"""

from app.tools.classify import (
    classify_reviews,
    detect_aspects,
    extract_rating,
    split_reviews,
)
from app.tools.credibility import detect_rating_gap
from app.tools.sentiment import score_sentiment


class TestClassify:
    def test_별점_별표기_추출(self):
        assert extract_rating("★★★★☆ 괜찮아요") == 4.0
        assert extract_rating("⭐⭐⭐⭐⭐ 최고") == 5.0

    def test_별점_숫자표기_추출(self):
        assert extract_rating("별점 4.5 / 배송 빠름") == 4.5
        assert extract_rating("평점: 3 보통입니다") == 3.0
        assert extract_rating("5점 만점에 5점") == 5.0
        assert extract_rating("4/5 무난") == 4.0

    def test_별점_없으면_None(self):
        assert extract_rating("그냥 그래요") is None

    def test_6점은_별점이_아님(self):
        assert extract_rating("6점") is None

    def test_빈줄로_리뷰_분리(self):
        raw = "첫 번째 리뷰입니다\n\n두 번째 리뷰입니다\n\n\n세 번째"
        assert len(split_reviews(raw)) == 3

    def test_줄바꿈만_있어도_분리(self):
        raw = "리뷰 하나\n리뷰 둘\n리뷰 셋"
        assert len(split_reviews(raw)) == 3

    def test_목록기호_제거(self):
        assert split_reviews("- 좋아요\n- 별로예요")[0] == "좋아요"
        assert split_reviews("1. 좋아요\n2. 별로예요")[1] == "별로예요"

    def test_속성_태깅(self):
        assert "배송" in detect_aspects("배송이 총알같이 왔어요")
        assert "품질" in detect_aspects("마감이 좀 허접하네요")
        assert detect_aspects("ㅇㅇ") == []

    def test_전체_분류_결과(self):
        raw = "★★★★★ 배송 빠르고 좋아요\n\n★★☆☆☆ 품질이 별로입니다"
        result = classify_reviews(raw)
        assert result["count"] == 2
        assert result["avg_rating"] == 3.5
        assert result["rating_coverage"] == 1.0


class TestSentiment:
    def test_긍정_리뷰(self):
        reviews = [{"id": 1, "body": "정말 만족합니다 최고예요", "length": 12}]
        result = score_sentiment(reviews, method="lexicon")
        assert result["scores"][0]["polarity"] == "긍정"
        assert result["scores"][0]["implied_rating"] > 3.0

    def test_부정_리뷰(self):
        reviews = [{"id": 1, "body": "불량품이 왔고 최악입니다 환불", "length": 16}]
        result = score_sentiment(reviews, method="lexicon")
        assert result["scores"][0]["polarity"] == "부정"
        assert result["scores"][0]["implied_rating"] < 3.0

    def test_부정어_뒤집기(self):
        """'안 좋아요'가 긍정으로 잡히면 안 된다."""
        reviews = [{"id": 1, "body": "별로 안 좋아요", "length": 8}]
        result = score_sentiment(reviews, method="lexicon")
        assert result["scores"][0]["score"] < 0

    def test_빈_입력(self):
        result = score_sentiment([], method="lexicon")
        assert result["scores"] == []


class TestCredibility:
    def _analyze(self, raw: str) -> dict:
        classified = classify_reviews(raw)
        sentiment = score_sentiment(classified["reviews"], method="lexicon")
        return detect_rating_gap(classified, sentiment)

    def test_별점_괴리_탐지(self):
        """별 5개인데 본문은 불만인 리뷰를 잡아야 한다."""
        raw = "★★★★★ 불량이고 최악이에요 환불하고 싶습니다 정말 후회합니다"
        result = self._analyze(raw)
        assert result["flagged_count"] >= 1
        assert "rating_gap" in result["flagged"][0]["signals"]

    def test_알맹이없는_칭찬_탐지(self):
        raw = "★★★★★ 좋아요\n\n★★★★★ 굿\n\n★★★★★ 최고"
        result = self._analyze(raw)
        assert result["flagged_count"] == 3

    def test_중복_리뷰_탐지(self):
        raw = (
            "★★★★★ 배송도 빠르고 제품 품질도 아주 만족스럽습니다 재구매 의사 있어요\n\n"
            "★★★★★ 배송도 빠르고 제품 품질도 아주 만족스럽습니다 재구매 의사 있어요\n\n"
            "★★★☆☆ 사이즈가 생각보다 작게 나와서 한 치수 크게 사는 걸 추천드립니다"
        )
        result = self._analyze(raw)
        assert len(result["duplicate_clusters"]) == 1
        assert len(result["duplicate_clusters"][0]) == 2

    def test_정상_리뷰는_통과(self):
        raw = (
            "★★★★☆ 3주 정도 써봤는데 배터리가 하루 반 정도 갑니다. "
            "무게는 조금 있는 편이라 오래 들고 있으면 손목이 아파요.\n\n"
            "★★★☆☆ 화면은 선명한데 스피커 소리가 좀 작습니다. "
            "가격 생각하면 이 정도는 감수할 만합니다."
        )
        result = self._analyze(raw)
        assert result["trust_score"] >= 70

    def test_제품얘기_없이_배송만(self):
        raw = "★★★★★ 배송이 정말 빨라요 택배 하루만에 도착했습니다 포장도 꼼꼼하고요"
        result = self._analyze(raw)
        signals = result["flagged"][0]["signals"]
        assert "non_product_only" in signals

    def test_신뢰도_점수_범위(self):
        raw = "★★★★★ 좋아요\n\n★★★★★ 좋아요\n\n★★★★★ 좋아요"
        result = self._analyze(raw)
        assert 0 <= result["trust_score"] <= 100
