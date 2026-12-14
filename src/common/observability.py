from langfuse import Langfuse, get_client
from langfuse.langchain import CallbackHandler

from common.config import Settings
from common.logger import get_logger

logger = get_logger(__name__)

_enabled = False # init_langfuse가 클라이언트를 만들었을 때만 True


def init_langfuse(settings: Settings) -> bool:
    """앱 시작 때 한 번 호출한다. 키가 하나라도 없으면 추적을 끄고 False를 돌려준다."""
    global _enabled
    secret_key = settings.langfuse_secret_key.get_secret_value()
    if not (settings.langfuse_public_key and secret_key):
        logger.info("[Langfuse] 키가 없어 추적을 끕니다.")
        _enabled = False
        return False
    # Langfuse 클라이언트는 싱글턴이라, 여기서 한 번 만들면 CallbackHandler()가 이것을 쓴다.
    Langfuse(
        public_key=settings.langfuse_public_key,
        secret_key=secret_key,
        base_url=settings.langfuse_base_url,
    )
    _enabled = True
    return True

def get_langfuse_callback() -> list[CallbackHandler]:
    """그래프 실행 config의 callback에 그대로 넣는다. 추적이 꺼져 있으면 빈 리스트."""
    return [CallbackHandler()] if _enabled else []


def shutdown_langfuse() -> None:
    """앱 종료 때 호출한다. 아직 보내지 않은 추적 데이터를 내보낸다."""
    if _enabled:
        get_client().shutdown()
