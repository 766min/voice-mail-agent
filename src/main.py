from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from common.exception_handlers import register_exception_handlers
from common.config import get_settings
from common.logger import get_logger, setup_logging
from voice_mail.presentation.error_handlers import register_voice_mail_error_handlers
from voice_mail.presentation.routers.v1.router import router as voice_mail_router
from voice_mail.presentation.routers.web import router as web_router
from voice_mail.presentation.routers.ws import router as ws_router
from wiring import init_infrastructure, shutdown_infrastructure, wire_dependencies

setup_logging(get_settings().logging_mode)
logger = get_logger("main")


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("애플리케이션 시작: DB 풀과 테이블 준비")
    await init_infrastructure()
    yield
    logger.info("애플리케이션 종료: 리소스 해제")
    await shutdown_infrastructure()


app = FastAPI(title="음성 비즈니스 메일 에이전트", version="1.0.0", lifespan=lifespan)

register_exception_handlers(app)
register_voice_mail_error_handlers(app)
wire_dependencies(app)
app.include_router(voice_mail_router)
app.include_router(web_router)
# Tailwind CLI가 만든 app.css를 /static/app.css로 내보낸다. 경로는 실행 위치가 아니라 이 파일 기준이다.
app.mount("/static", StaticFiles(directory=Path(__file__).resolve().parent / "voice_mail/presentation/static"), name="static")
app.include_router(ws_router)
