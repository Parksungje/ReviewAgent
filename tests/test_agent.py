"""에이전트·서비스 테스트. 가짜 LLM 클라이언트로 네트워크 없이 검증한다."""

from types import SimpleNamespace

from app.agent import ReviewAgent
from app.config import Settings
from app.pipeline import ReviewPipeline
from app.service import ReviewAnalysisService
from app.tools import registry

REVIEWS = "★★★★★ 배송 빨라요 최고\n\n★☆☆☆☆ 두 번 쓰고 고장났어요 최악"


def _tool_use(name, input_=None, id_="t1"):
    return SimpleNamespace(type="tool_use", name=name, input=input_ or {}, id=id_)


def _text(text):
    return SimpleNamespace(type="text", text=text)


class ScriptedLlm:
    model = "fake-model"

    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = 0

    def create(self, **kwargs):
        self.calls += 1
        response = self._responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


class FailingLlm:
    model = "fake-model"

    def create(self, **kwargs):
        raise RuntimeError("down")


def _settings():
    return Settings(api_key="test")


def test_에이전트가_도구를_순서대로_호출하고_리포트를_반환():
    llm = ScriptedLlm(
        [
            SimpleNamespace(stop_reason="tool_use", content=[_tool_use("classify_reviews")]),
            SimpleNamespace(
                stop_reason="tool_use",
                content=[_tool_use("score_sentiment", {"method": "lexicon"}, "t2")],
            ),
            SimpleNamespace(stop_reason="tool_use", content=[_tool_use("detect_rating_gap", id_="t3")]),
            SimpleNamespace(stop_reason="end_turn", content=[_text("## 한 줄 요약\n끝")]),
        ]
    )
    agent = ReviewAgent(llm, registry, _settings(), ReviewPipeline(_settings()))

    result = agent.run(REVIEWS)

    assert result["mode"] == "agent"
    assert result["model"] == "fake-model"
    assert result["report"].startswith("## 한 줄 요약")
    assert [t["tool"] for t in result["trace"]] == [
        "classify_reviews",
        "score_sentiment",
        "detect_rating_gap",
    ]
    assert result["credibility"]["total_reviews"] == 2


def test_API_실패시_파이프라인으로_폴백():
    agent = ReviewAgent(FailingLlm(), registry, _settings(), ReviewPipeline(_settings()))
    result = agent.run(REVIEWS)
    assert result["mode"] == "pipeline"
    assert "API 호출 실패" in result["fallback_reason"]


def test_서비스는_에이전트가_없으면_파이프라인을_쓴다():
    service = ReviewAnalysisService(ReviewPipeline(_settings()), None, "키 없음")
    result = service.analyze(REVIEWS)
    assert result["mode"] == "pipeline"
    assert result["fallback_reason"] == "키 없음"
    assert not service.llm_enabled


def test_서비스는_lexicon_요청시_에이전트를_건너뛴다():
    llm = ScriptedLlm([])
    agent = ReviewAgent(llm, registry, _settings(), ReviewPipeline(_settings()))
    service = ReviewAnalysisService(ReviewPipeline(_settings()), agent)
    result = service.analyze(REVIEWS, method="lexicon")
    assert result["mode"] == "pipeline"
    assert llm.calls == 0
