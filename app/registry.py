"""도구 레지스트리.

@tool 데코레이터를 붙이면 도구가 등록되고, Anthropic Messages API가 요구하는
tools 스키마가 자동으로 만들어진다. 새 도구를 추가할 때
agent.py를 건드릴 필요가 없게 하려고 이 구조를 썼다.

도구 함수는 (ctx, **kwargs) 형태로 호출된다. ctx는 요청 하나당 하나씩
만들어지는 AnalysisContext로, 도구 사이에 큰 JSON을 주고받지 않기 위한
공유 저장소다. LLM에게는 얇은 파라미터만 노출된다.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any


@dataclass
class AnalysisContext:
    """요청 1건의 분석 상태. 도구들이 여기에 결과를 쌓는다."""

    raw_text: str
    classified: dict | None = None
    sentiment: dict | None = None
    credibility: dict | None = None
    trace: list[dict] = field(default_factory=list)
    llm: Any = None

    def log(self, name: str, args: dict, summary: str) -> None:
        self.trace.append({"tool": name, "args": args, "summary": summary})


@dataclass
class ToolSpec:
    name: str
    description: str
    input_schema: dict
    handler: Callable[..., dict]

    def to_anthropic(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": self.input_schema,
        }


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}

    def tool(self, name: str, description: str, input_schema: dict | None = None):
        """도구 등록 데코레이터."""

        def decorator(fn: Callable[..., dict]) -> Callable[..., dict]:
            self._tools[name] = ToolSpec(
                name=name,
                description=description,
                input_schema=input_schema
                or {"type": "object", "properties": {}, "required": []},
                handler=fn,
            )
            return fn

        return decorator

    def schemas(self) -> list[dict]:
        return [spec.to_anthropic() for spec in self._tools.values()]

    def names(self) -> list[str]:
        return list(self._tools)

    def call(self, name: str, ctx: AnalysisContext, args: dict[str, Any]) -> dict:
        """도구를 실행한다. 실패는 예외 대신 에러 딕셔너리로 돌려준다.

        LLM이 스스로 복구(다른 도구를 먼저 호출)할 수 있게 하기 위해서다.
        """
        spec = self._tools.get(name)
        if spec is None:
            return {"error": f"'{name}' 도구는 등록되어 있지 않습니다.",
                    "available": self.names()}
        try:
            return spec.handler(ctx, **(args or {}))
        except TypeError as exc:
            return {"error": f"인자가 올바르지 않습니다: {exc}"}
        except Exception as exc:  # noqa: BLE001
            return {"error": f"{name} 실행 중 오류: {exc}"}


registry = ToolRegistry()
