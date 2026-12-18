"""에이전트 본체.

Claude에게 도구 3개를 쥐여주고, 모델이 스스로 순서를 정해 호출하게 한다.
stop_reason이 "tool_use"인 동안 루프를 돌면서 도구를 실행하고 tool_result를
돌려주는, 표준적인 tool use 라운드트립이다. API 호출이 실패하면 주입받은
파이프라인으로 내려간다.
"""

from __future__ import annotations

import logging

from app.config import Settings
from app.llm import LlmClient, response_text
from app.pipeline import ReviewPipeline
from app.registry import AnalysisContext, ToolRegistry
from app.serialization import analysis_result, to_json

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

USER_PROMPT = (
    "아래 리뷰들을 분석해줘. 리뷰 원문은 서버가 이미 들고 있으니 "
    "도구를 호출해서 읽으면 된다.\n\n(총 {length}자)"
)
TURN_LIMIT_REPORT = "분석이 제한 턴 수 안에 끝나지 않았습니다. 아래 도구 결과를 참고하세요."


class ReviewAgent:
    def __init__(
        self,
        llm: LlmClient,
        tools: ToolRegistry,
        settings: Settings,
        fallback: ReviewPipeline,
    ) -> None:
        self._llm = llm
        self._tools = tools
        self._settings = settings
        self._fallback = fallback

    def run(self, raw_text: str, max_turns: int | None = None) -> dict:
        ctx = AnalysisContext(raw_text=raw_text[: self._settings.max_chars], llm=self._llm)
        messages: list[dict] = [
            {"role": "user", "content": USER_PROMPT.format(length=len(ctx.raw_text))}
        ]
        turns = max_turns or self._settings.max_agent_turns

        for turn in range(turns):
            try:
                response = self._llm.create(
                    max_tokens=4096,
                    system=SYSTEM_PROMPT,
                    tools=self._tools.schemas(),
                    tool_choice={"type": "auto", "disable_parallel_tool_use": True},
                    messages=messages,
                )
            except Exception as exc:  # noqa: BLE001
                logger.exception("Claude 호출 실패")
                return self._fallback.run(raw_text, reason=f"API 호출 실패: {exc}")

            messages.append({"role": "assistant", "content": response.content})
            if response.stop_reason != "tool_use":
                return self._result(ctx, response_text(response))

            messages.append({"role": "user", "content": self._run_tools(ctx, response, turn)})

        logger.warning("최대 턴(%s) 도달", turns)
        return self._result(ctx, TURN_LIMIT_REPORT)

    def _run_tools(self, ctx: AnalysisContext, response, turn: int) -> list[dict]:
        results = []
        for block in response.content:
            if block.type != "tool_use":
                continue
            logger.info("[turn %s] 도구 호출: %s %s", turn, block.name, block.input)
            result = self._tools.call(block.name, ctx, dict(block.input or {}))
            results.append(
                {
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": to_json(result),
                    **({"is_error": True} if "error" in result else {}),
                }
            )
        return results

    def _result(self, ctx: AnalysisContext, report: str) -> dict:
        return analysis_result(ctx, "agent", report, model=self._llm.model)
