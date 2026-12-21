"""Runtime settings, read from the environment and ``.env``."""

from __future__ import annotations

import socket
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

    redis_url: str = "redis://localhost:6379/0"
    database_url: str = "postgresql://thoondil:change-me@localhost:5432/thoondil"
    ollama_base_url: str = "http://localhost:11434"
    llm_model: str = "qwen3:8b"
    drafter: Literal["ollama", "stub"] = "ollama"
    llm_timeout_s: float = 180
    consumer_group: str = "conversation-agent"
    consumer_name: str = Field(default_factory=socket.gethostname)
    block_ms: int | None = 5000
    idle_sleep_s: float = 0.5
    max_draft_chars: int = 1000
    retry_backoff_s: float = 10
    console_port: int = 8765
