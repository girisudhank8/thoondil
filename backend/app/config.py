"""Runtime settings, read from the environment and ``.env``."""

from __future__ import annotations

import socket
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

    # 127.0.0.1, not localhost: Windows tries IPv6 first and loses 2 s per connection
    redis_url: str = "redis://127.0.0.1:6379/0"
    database_url: str = "postgresql://thoondil:change-me@127.0.0.1:5432/thoondil"
    ollama_base_url: str = "http://127.0.0.1:11434"
    llm_model: str = "qwen3:8b"
    groq_api_key: SecretStr = SecretStr("")
    groq_model: str = "openai/gpt-oss-120b"
    groq_timeout_s: float = 60
    # "groq" sends recordings to Groq, so it has its own switch: DRAFTER=groq does not turn it on
    speech: Literal["off", "groq"] = "off"
    groq_speech_model: str = "whisper-large-v3"
    drafter: Literal["groq", "ollama", "stub"] = "ollama"
    llm_timeout_s: float = 180
    consumer_group: str = "conversation-agent"
    consumer_name: str = Field(default_factory=socket.gethostname)
    # below redis-py's 5 s socket timeout, or every quiet spell looks like Redis is down
    block_ms: int | None = 2000
    idle_sleep_s: float = 0.5
    max_draft_chars: int = 1000
    retry_backoff_s: float = 10
    console_port: int = 8765
