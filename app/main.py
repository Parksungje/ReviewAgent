"""FastAPI 서버.

엔드포인트
  GET  /            웹 UI
  GET  /health      상태 확인 (LLM 사용 가능 여부 포함)
  GET  /api/tools   등록된 도구 목록과 스키마
  POST /api/analyze 리뷰 분석 (에이전트 모드)
  POST /api/pipeline 리뷰 분석 (LLM 없이 도구만)
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.agent import run_agent, run_pipeline
from app.config import settings
from app.tools import registry

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

WEB_DIR = Path(__file__).resolve().parent.parent / "web"

app = FastAPI(
    title="리뷰 감성 분석 에이전트",
    description="쇼핑몰 리뷰를 붙여넣으면 장단점과 별점 괴리를 리포트로 정리합니다.",
    version="1.0.0",
)


class AnalyzeRequest(BaseModel):
    text: str = Field(..., description="붙여넣은 리뷰 원문")
    method: Literal["auto", "llm", "lexicon"] = Field("auto", description="분석 방식")


@app.get("/health")
def health() -> dict:
    return {
        "status": "ok",
        "llm_enabled": settings.llm_enabled,
        "model": settings.model if settings.llm_enabled else None,
        "tools": registry.names(),
    }


@app.get("/api/tools")
def list_tools() -> dict:
    return {"count": len(registry.names()), "tools": registry.schemas()}


def _validated_text(req: AnalyzeRequest) -> str:
    text = (req.text or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="리뷰 텍스트가 비어 있습니다.")
    if len(text) > settings.max_chars:
        raise HTTPException(
            status_code=413,
            detail=f"입력이 너무 깁니다. {settings.max_chars}자 이하로 줄여주세요.",
        )
    return text


@app.post("/api/analyze")
def analyze(req: AnalyzeRequest) -> dict:
    text = _validated_text(req)
    if req.method == "lexicon":
        return run_pipeline(text, reason="사용자가 lexicon 모드를 선택했습니다")
    return run_agent(text)


@app.post("/api/pipeline")
def pipeline(req: AnalyzeRequest) -> dict:
    return run_pipeline(_validated_text(req), reason="파이프라인 엔드포인트 직접 호출")


@app.get("/")
def index() -> FileResponse:
    return FileResponse(WEB_DIR / "index.html")


if WEB_DIR.exists():
    app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")
