"""실제 모델 + PostgreSQL로 WAV 하나를 끝까지 돌린다. 어댑터를 조립하는 곳은 여기 한 군데뿐이다."""
import asyncio
import sys
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from common.config import get_settings
from common.database import DatabaseManager
from common.logger import setup_logging
from common.llm import get_audio_llm, get_llm
from voice_mail.infrastructure.langgraph.nodes import VoiceMailNodes
from voice_mail.infrastructure.langgraph.workflow import build_workflow_graph
from voice_mail.infrastructure.llm.audio_transcriber import LlmAudioTranscriber
from voice_mail.infrastructure.llm.mail_writer import LlmMailWriter
from voice_mail.infrastructure.memory.mail_sender import LoggingMailSender
from voice_mail.infrastructure.postgres.contact_repository import PgContactRepository

db_manager = DatabaseManager(get_settings())


async def main(audio_path: str, thread_id: str) -> None:
    await db_manager.initialize()
    try:
        contacts = PgContactRepository(db_manager)
        await contacts.setup()
        nodes = VoiceMailNodes(
            transcriber=LlmAudioTranscriber(get_audio_llm()),
            writer=LlmMailWriter(get_llm()),
            contacts=contacts,
            sender=LoggingMailSender(),
        )
        # 체크포인터에 풀을 통째로 넘긴다. 저장할 때마다 풀에서 커넥션을 빌렸다가 돌려준다.
        graph = build_workflow_graph(nodes).compile(checkpointer=AsyncPostgresSaver(db_manager.pool))
        config = {"configurable": {"thread_id": thread_id}}
        final = await graph.ainvoke({"thread_id": thread_id, "audio_path": audio_path, "iteration_count": 0}, config)
        for key in ("transcript", "recipient_name", "recipient_email", "contact_action", "subject", "quality_score", "status"):
            print(f"{key}: {final.get(key)}")
    finally:
        await db_manager.close()


if __name__ == "__main__":
    setup_logging(get_settings().logging_mode)
    # 윈도우의 기본 루프(Proactor)로는 psycopg 비동기 연결을 열 수 없어서 Selector 루프로 실행한다.
    asyncio.run(main(sys.argv[1], sys.argv[2]), loop_factory=asyncio.SelectorEventLoop)
