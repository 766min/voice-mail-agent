from fastapi import FastAPI
from common.config import get_settings
from common.observability import init_langfuse, shutdown_langfuse
from wiring.voice_mail import contact_repository, db_manager, wire_voice_mail_dependencies


async def init_infrastructure() -> None:
    init_langfuse(get_settings())
    await db_manager.initialize()
    await contact_repository.setup()


async def shutdown_infrastructure() -> None:
    await db_manager.close()
    shutdown_langfuse()


def wire_dependencies(app: FastAPI) -> None:
    wire_voice_mail_dependencies(app)


__all__ = ["init_infrastructure", "shutdown_infrastructure", "wire_dependencies"]
