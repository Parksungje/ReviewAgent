"""분석 방식 선택. 에이전트를 쓸 수 없으면 파이프라인으로 처리한다."""

from __future__ import annotations

from app.agent import ReviewAgent
from app.pipeline import ReviewPipeline


class ReviewAnalysisService:
    def __init__(
        self,
        pipeline: ReviewPipeline,
        agent: ReviewAgent | None,
        unavailable_reason: str = "",
    ) -> None:
        self._pipeline = pipeline
        self._agent = agent
        self._unavailable_reason = unavailable_reason

    @property
    def llm_enabled(self) -> bool:
        return self._agent is not None

    def analyze(self, text: str, method: str = "auto") -> dict:
        if method == "lexicon":
            return self._pipeline.run(text, reason="사용자가 lexicon 모드를 선택했습니다")
        if self._agent is None:
            return self._pipeline.run(text, reason=self._unavailable_reason)
        return self._agent.run(text)

    def run_pipeline(self, text: str) -> dict:
        return self._pipeline.run(text, reason="파이프라인 엔드포인트 직접 호출")
