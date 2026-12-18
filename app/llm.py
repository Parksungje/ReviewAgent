"""LLM 호출 추상화.

에이전트와 감성 채점 도구는 Anthropic SDK를 직접 만들지 않고 LlmClient에만
의존한다. 테스트에서는 가짜 클라이언트를 넣어 네트워크 없이 검증할 수 있다.
"""

from __future__ import annotations

import logging
from typing import Any, Protocol

from app.config import Settings

logger = logging.getLogger(__name__)


class LlmClient(Protocol):
    model: str

    def create(self, **kwargs: Any) -> Any: ...


class AnthropicLlmClient:
    def __init__(self, sdk_client: Any, model: str) -> None:
        self._client = sdk_client
        self.model = model

    def create(self, **kwargs: Any) -> Any:
        return self._client.messages.create(model=self.model, **kwargs)


def create_llm_client(settings: Settings) -> tuple[LlmClient | None, str]:
    """사용 가능한 LLM 클라이언트와, 없을 때 그 이유를 돌려준다."""
    if not settings.api_key:
        return None, "ANTHROPIC_API_KEY가 설정되지 않았습니다"
    try:
        import anthropic
    except ImportError:
        logger.warning("anthropic 패키지가 없어 lexicon으로 대체합니다.")
        return None, "anthropic 패키지가 설치되지 않았습니다"
    return AnthropicLlmClient(anthropic.Anthropic(api_key=settings.api_key), settings.model), ""


def response_text(response: Any) -> str:
    return "".join(b.text for b in response.content if b.type == "text")
