"""의존성 조립 지점."""

from __future__ import annotations

from app.agent import ReviewAgent
from app.config import Settings
from app.llm import create_llm_client
from app.pipeline import ReviewPipeline
from app.registry import ToolRegistry
from app.service import ReviewAnalysisService


def build_service(settings: Settings, tools: ToolRegistry) -> ReviewAnalysisService:
    pipeline = ReviewPipeline(settings)
    llm, reason = create_llm_client(settings)
    agent = ReviewAgent(llm, tools, settings, pipeline) if llm else None
    return ReviewAnalysisService(pipeline, agent, reason)
