import logging
import logging.config
from contextvars import ContextVar

# 요청마다 다른 값을 갖는 변수. 미들웨어가 요청 시작 때 값을 넣는다.
request_id_var: ContextVar[str] = ContextVar("request_id", default="-")


class RequestIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_var.get()
        return True

def setup_logging(level: str = "info") -> None:
    """앱 시작(lifespan)이나 스크립트 시작에서 한 번만 호출한다."""
    logging.config.dictConfig({
        "version": 1,
        "disable_existing_loggers": False,
        "filters": {"request_id": {"()": RequestIdFilter}},
        "formatters": {
            "default": {
                "format": "%(asctime)s [%(levelname)s] [%(request_id)s] %(name)s (%(filename)s:%(lineno)d) - %(message)s",
                "datefmt": "%Y-%m-%d %H:%M:%S",
            }
        },
        "handlers": {
            "console": {"class": "logging.StreamHandler", "formatter": "default", "filters": ["request_id"]}
        },
        "root": {"level": level.upper(), "handlers": ["console"]},
    })

def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)