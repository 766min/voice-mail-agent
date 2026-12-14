import pytest
from fakes import FakeTranscriber, RecordingMailSender, ScriptedMailWriter
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from pg_test_db import ensure_test_database, pg_test_url
from common.config import get_settings
from common.database import DatabaseManager
from voice_mail.domain.mail import Contact, EmailAddress, MailFacts
from voice_mail.infrastructure.langgraph.nodes import VoiceMailNodes
from voice_mail.infrastructure.langgraph.workflow import build_workflow_graph
from voice_mail.infrastructure.postgres.contact_repository import PgContactRepository


@pytest.fixture
async def db():
    # 앱 DB(voice_mail)가 아니라 테스트 전용 DB(voice_mail_test)를 쓴다. 그래서 아래 DROP이 앱 주소록을 지우지 않는다.
    url = pg_test_url()
    try:
        await ensure_test_database(url)
        manager = DatabaseManager(get_settings().model_copy(update={"database_url": url}))
        await manager.initialize()
    except Exception as exc:  # DB 컨테이너가 꺼져 있으면 이 파일만 건너뛴다
        pytest.skip(f"PostgreSQL에 연결할 수 없음: {exc}")
    async with manager.pool.connection() as conn:
        await conn.execute("DROP TABLE IF EXISTS contacts")
    yield manager
    await manager.close()


async def test_contact_repository_round_trip(db):
    repo = PgContactRepository(db)
    await repo.setup()

    await repo.add(Contact("김민지", EmailAddress("minji@example.com")))
    await repo.add(Contact("김민지", EmailAddress("minji@example.com")))   # 같은 이메일은 한 번만
    await repo.change_email("김민지", EmailAddress("minji.kim@example.com"))

    found = await repo.find_by_name("김민지")
    assert [c.email.value for c in found] == ["minji.kim@example.com"]
    assert await repo.find_by_name("없는사람") == []


async def test_history_survives_new_graph_instance(db):
    """그래프를 새로 compile해도(서버 재시작과 같다) 같은 thread_id의 이력을 DB에서 읽는다."""
    repo = PgContactRepository(db)
    await repo.setup()
    facts = MailFacts("몬치치", "mcc@example.com", "견적서 요청", None)
    thread = "pg-history-1"
    config = {"configurable": {"thread_id": thread}}
    async with db.pool.connection() as conn:
        await conn.execute("DELETE FROM checkpoint_writes WHERE thread_id = %s", (thread,))
        await conn.execute("DELETE FROM checkpoint_blobs WHERE thread_id = %s", (thread,))
        await conn.execute("DELETE FROM checkpoints WHERE thread_id = %s", (thread,))

    nodes = VoiceMailNodes(FakeTranscriber("전사문"), ScriptedMailWriter(facts, [2, 4]), repo, RecordingMailSender())
    first = build_workflow_graph(nodes).compile(checkpointer=AsyncPostgresSaver(db.pool))
    await first.ainvoke({"thread_id": thread, "audio_path": "a.wav", "iteration_count": 0}, config)

    second = build_workflow_graph(nodes).compile(checkpointer=AsyncPostgresSaver(db.pool))
    state = await second.aget_state(config)
    history = [s async for s in second.aget_state_history(config)]

    assert state.values["status"] == "SENT"
    assert [r["score"] for r in state.values["review_history"]] == [2, 4]
    assert len(history) > 1
    assert [c.email.value for c in await repo.find_by_name("몬치치")] == ["mcc@example.com"]
