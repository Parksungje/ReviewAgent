"""환경 변수 설정.

.env 파일이 있으면 읽고, 없으면 OS 환경 변수를 쓴다.
API 키가 없어도 서버는 뜬다 (lexicon 모드로 동작).
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _load_dotenv() -> None:
    """python-dotenv가 있으면 쓰고, 없으면 직접 파싱한다."""
    env_path = Path(__file__).resolve().parent.parent / ".env"
    if not env_path.exists():
        return
    try:
        from dotenv import load_dotenv

        load_dotenv(env_path)
        return
    except ImportError:
        pass

    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


_load_dotenv()


@dataclass
class Settings:
    api_key: str = field(default_factory=lambda: os.getenv("ANTHROPIC_API_KEY", ""))
    model: str = field(default_factory=lambda: os.getenv("MODEL", "claude-sonnet-5-5"))
    max_reviews: int = field(default_factory=lambda: int(os.getenv("MAX_REVIEWS", "200")))
    max_chars: int = field(default_factory=lambda: int(os.getenv("MAX_CHARS", "60000")))
    max_agent_turns: int = field(default_factory=lambda: int(os.getenv("MAX_AGENT_TURNS", "8")))

    @property
    def llm_enabled(self) -> bool:
        return bool(self.api_key)


settings = Settings()
