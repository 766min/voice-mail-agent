from fastapi import FastAPI
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from common.config import get_settings
from common.database import DatabaseManager
from common.llm import get_audio_llm, get_llm
from common.observability import get_langfuse_callback
from voice_mail.application.service import VoiceMailApplicationService
from voice_mail.domain.service.rule_checked_writer import RuleCheckedMailWriter
from voice_mail.infrastructure.langgraph.engine import LangGraphVoiceMailEngine
from voice_mail.infrastructure.langgraph.nodes import VoiceMailNodes
from voice_mail.infrastructure.langgraph.workflow import build_workflow_graph
from voice_mail.infrastructure.llm.audio_transcriber import LlmAudioTranscriber
from voice_mail.infrastructure.llm.mail_writer import LlmMailWriter
from voice_mail.infrastructure.mcp.mail_sender import McpMailSender
from voice_mail.infrastructure.postgres.contact_repository import PgContactRepository
from voice_mail.infrastructure.storage.local_audio_storage import LocalAudioStorage
from voice_mail.presentation.dependencies import provide_voice_mail_service

# 어댑터(플러그)를 만드는 곳은 여기 한 군데다.
settings = get_settings()
db_manager = DatabaseManager(settings)
contact_repository = PgContactRepository(db_manager)
nodes = VoiceMailNodes(
    transcriber=LlmAudioTranscriber(get_audio_llm()),
    writer=RuleCheckedMailWriter(LlmMailWriter(get_llm())),   # LLM 검수 + 코드 규칙
    contacts=contact_repository,
    sender=McpMailSender(settings.mcp_server_url),
)
engine = LangGraphVoiceMailEngine(
    build_workflow_graph(nodes, require_approval=True),   # 발송 전에 사람 승인 (10단계)
    checkpointer_factory=lambda: AsyncPostgresSaver(db_manager.pool),
    # 실행할 때마다 부른다. Langfuse가 꺼져 있으면 빈 목록이라 추적 없이 돈다.
    callbacks_factory=get_langfuse_callback,
)
service = VoiceMailApplicationService(engine, LocalAudioStorage(settings.upload_dir))


def wire_voice_mail_dependencies(app: FastAPI) -> None:
    app.dependency_overrides[provide_voice_mail_service] = lambda: service
