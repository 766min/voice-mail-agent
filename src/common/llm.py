from functools import lru_cache

from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel

from common.config import get_settings


@lru_cache
def get_llm() -> BaseChatModel:
    """추출/검수/보완용 텍스트 모델. 한 번 만들어 재사용한다."""
    s = get_settings()
    return init_chat_model(
        model=s.llm_model,
        model_provider=s.llm_provider,
        api_key=s.openai_api_key,
        reasoning_effort=s.reasoning_effort,
        timeout=s.llm_timeout_seconds,
        max_retries=s.llm_max_retries,
    )

@lru_cache
def get_audio_llm() -> BaseChatModel:
    """음성 전사용 모델. model_provider를 빼면 gemini 이름이 google_vertexai로 추론된다."""
    s = get_settings()
    return init_chat_model(
        model=s.audio_model,
        model_provider=s.audio_provider,
        api_key=s.audio_api_key,
        timeout=s.llm_timeout_seconds,
        max_retries=s.llm_max_retries,
    )