from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    # extra="ignore": 기본값 forbid면 .env에 정의 안 된 키가 하나만 있어도 시작 시 오류
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # 텍스트 모델 : 추출/검수/보완
    openai_api_key: SecretStr # 기본값 없음 -> 없으면 앱 시작 시 바로 실패
    llm_provider: str = "openai"
    llm_model: str = "gpt-6-luna"
    reasoning_effort: Literal["low", "medium", "high"] = "low"

    # 오디오 모델 : 음성 전사 (.env 이름은 GOOGLE_API_KEY)
    audio_api_key: SecretStr = Field(validation_alias="GOOGLE_API_KEY")
    audio_provider: str = "google_genai"
    audio_model: str = "gemini-3.5-flash"

    # LLM 호출 공통
    llm_timeout_seconds: float = 60.0
    llm_max_retries: int = 2

    # PostgreSQL (psycopg는 postgresql://형식만 받는다)
    database_url: str = "postgresql://postgres:postgres@127.0.0.1:5435/voice_mail"
    db_pool_min_size: int = 1
    db_pool_max_size: int = 10
    db_pool_timeout_seconds: float = 10.0

    upload_dir: str = "data/uploads"
    mcp_server_url: str = "http://127.0.0.1:8001/mcp"

    # Langfuse (키를 비워 두면 추적을 끈다)
    langfuse_public_key: str = ""
    langfuse_secret_key: SecretStr = SecretStr("")
    langfuse_base_url: str = "http://127.0.0.1:3000"

    logging_mode: Literal["debug", "info", "warning", "error"] = "info"
    logger_name: str = "voice-mail-api"


@lru_cache
def get_settings() -> Settings:
    return Settings()