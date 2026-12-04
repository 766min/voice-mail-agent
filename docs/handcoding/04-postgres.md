# 4단계. PostgreSQL에 저장하기

> **완료 기준:** `uv run pytest`가 누적 10개 통과한다(DB 테스트 2개 포함). `run_pipeline.py`로 WAV를 처리한 뒤 **다른 프로세스**에서 `show_history.py`를 돌리면 같은 `thread_id`의 이력이 그대로 나온다. 같은 사람에게 두 번째로 보내면 주소록에 저장된 연락처를 다시 쓴다.

## 이 단계의 문제

3단계까지는 모든 것이 메모리에 있다.

1. **실행 이력이 사라진다.** `InMemorySaver`는 프로세스가 끝나면 기록을 버린다. 서버를 재시작하면 "이 메일이 몇 점을 거쳐 발송됐나"를 볼 수 없다.
2. **주소록이 사라진다.** `InMemoryContactRepository`도 마찬가지다. 어제 등록한 김민수의 이메일을 오늘은 모른다.
3. **10단계 승인 링크가 성립하지 않는다.** 링크는 몇 시간 뒤에 눌릴 수 있다. 그 사이 서버가 재시작되면 멈춰 있던 그래프를 잃는다.

이번 단계에서 체크포인터와 주소록을 PostgreSQL로 바꾼다. 바뀌는 곳은 **어댑터와 조립 코드**뿐이다. 노드, 그래프, 도메인은 그대로다.

```mermaid
flowchart LR
    N[VoiceMailNodes] --> P[[ContactRepository 포트]]
    P -.1~3단계.-> M[InMemoryContactRepository]
    P -.4단계부터.-> PG[PgContactRepository]
    G[그래프] --> C{체크포인터}
    C -.1~3단계.-> IM[InMemorySaver]
    C -.4단계부터.-> APS[AsyncPostgresSaver]
    PG --> POOL[(커넥션 풀)]
    APS --> POOL
    POOL --> DB[(PostgreSQL :5435)]
```

## 개념 노트

### 체크포인터를 PostgreSQL로: 프로세스가 끝나도 남는다

교안: Ch5 [3장 1강 체크포인터](https://app.notion.com/p/0f9d7350d19283b3b96f01a7287ec6a7), [3장 2강 외부 DB](https://app.notion.com/p/a46d7350d192839a8f1601c522de4004)

- 체크포인터는 노드가 끝날 때마다(super-step마다) 상태를 저장한다([Checkpointers 문서](https://docs.langchain.com/oss/python/langgraph/checkpointers)).
- `InMemorySaver`는 공식 문서에서도 "프로세스가 재시작되면 모든 체크포인트를 잃는다"고 한다. 운영에서는 `PostgresSaver` 같은 DB 체크포인터를 쓰라고 권한다.
- 0단계에서 이미 체크포인트 테이블 4개를 만들어 두었다. 이번 단계는 그 테이블에 실제로 쓰고 읽는다.

### 체크포인터에 커넥션 하나 대신 풀을 넘긴다 (교안과 다른 부분)

- 교안 실습1은 요청마다 `async with pool.connection() as conn:`으로 커넥션 하나를 빌리고, `AsyncPostgresSaver(conn)`으로 그래프를 compile한다. 그러면 그래프가 끝날 때까지(모델 호출 시간 포함) 커넥션 하나를 계속 잡고 있다.
- 설치된 소스(`langgraph/checkpoint/postgres/_ainternal.py`)를 보면 `AsyncPostgresSaver`는 커넥션 대신 **풀 자체**도 받는다. 이 경우 저장할 때마다 풀에서 빌렸다가 바로 돌려준다.
- 그래서 `AsyncPostgresSaver(db_manager.pool)`로 쓴다. 그래프를 앱 시작 때 한 번만 compile해 둘 수도 있다(5단계).

### 주소록은 같은 풀을 나눠 쓴다

- `PgContactRepository`는 생성자에서 `DatabaseManager`를 받고, 쿼리할 때마다 `db.pool.connection()`으로 커넥션을 빌린다.
- 풀은 `autocommit=True`라서 `INSERT`, `UPDATE`가 바로 반영된다. 따로 `commit()`을 부르지 않는다.
- 값은 `%s` 자리표시자와 튜플로 넘긴다. 문자열을 직접 이어 붙이면 SQL 인젝션이 된다([psycopg 문서](https://www.psycopg.org/psycopg3/docs/basic/params.html)).
- **이름에는 UNIQUE를 걸지 않는다.** 동명이인이 있을 수 있기 때문이다(11단계). 반면 이메일은 한 사람에게만 속하니 UNIQUE다.
- 테이블은 `CREATE TABLE IF NOT EXISTS`로 만든다. 여러 번 실행해도 안전하다.

### 테스트는 앱 DB가 아니라 테스트 전용 DB를 쓴다

- 주소록 테스트는 깨끗한 상태에서 시작하려고 `contacts` 테이블을 지우고(`DROP TABLE`) 다시 만든다. 이걸 앱이 쓰는 `voice_mail` DB에서 하면, `uv run pytest`를 돌릴 때마다 **직접 넣어 둔 연락처가 사라진다.** 검증 중에 실제로 이 일이 있었다.
- 그래서 같은 PostgreSQL 서버 안에 테스트 전용 DB `voice_mail_test`를 따로 둔다. `tests/pg_test_db.py`가 처음 실행할 때 이 DB를 만든다(`CREATE DATABASE`는 트랜잭션 안에서 못 하므로 autocommit 연결, [PostgreSQL 문서](https://www.postgresql.org/docs/current/sql-createdatabase.html)).
- `DatabaseManager`는 0단계부터 `Settings`를 받는다. 테스트는 설정을 복사하면서 주소만 바꿔 넘긴다: `DatabaseManager(get_settings().model_copy(update={"database_url": url}))`. `model_copy(update=...)`는 원래 설정을 건드리지 않고 새 객체를 만든다([Pydantic 문서](https://docs.pydantic.dev/latest/api/base_model/#pydantic.BaseModel.model_copy)).
- 실수 방지: 테스트 DB 주소가 앱 DB 주소와 같으면 바로 멈춘다. 다른 서버의 테스트 DB를 쓰려면 `.env`에 `TEST_DATABASE_URL`을 적는다.

### 윈도우 이벤트 루프: 스크립트와 테스트 모두 Selector

- 0단계에서 본 것처럼 윈도우 기본 루프(Proactor)로는 psycopg 비동기 연결이 안 된다.
- **스크립트:** `asyncio.run(main(), loop_factory=asyncio.SelectorEventLoop)`.
- **pytest:** `tests/conftest.py`에 `pytest_asyncio_loop_factories` 훅을 두면 모든 비동기 테스트가 그 루프로 돈다(설치된 pytest-asyncio 1.5.0 소스 `plugin.py`). 이 훅은 `None`을 돌려주면 오류가 나서, OS와 관계없이 Selector를 돌려준다. Selector 루프는 모든 OS에서 동작한다.

### 전사는 실행할 때마다 다를 수 있다 (검증 중 실제로 본 것)

- 같은 TTS 파일을 두 번 돌렸다. 첫 번째는 이메일을 `minso.kim@example.com`으로, 두 번째는 다른 철자로 받아 적었다.
- 그래서 두 번째 실행은 `contact_action`이 `MATCHED`가 아니라 `UPDATED`가 됐다. 같은 김민수인데 주소록의 이메일이 바뀐 것이다.
- 3단계에서 본 문제(말로 불러 준 이메일은 믿을 수 없다)가 DB에 쌓이면 이런 모습이 된다. 9단계(규칙 검사)와 10단계(승인)가 필요한 이유다.

## 코드

### 0. DB 컨테이너 켜기

0단계에서 만든 컨테이너가 꺼져 있으면 켠다.

```powershell
docker compose up -d
```

### 1. `src/voice_mail/infrastructure/postgres/contact_repository.py` — 새 파일

`ON CONFLICT (email) DO NOTHING`은 같은 이메일을 두 번 넣어도 오류 없이 넘어가게 한다. 다른 이름으로 이미 등록된 이메일을 덮어쓰지 않는 것은 일부러 고른 단순화라서 코드에 표시해 두었다.

```py
from common.database import DatabaseManager
from voice_mail.domain.mail import Contact, EmailAddress

# 이름은 같은 사람이 여럿일 수 있어 UNIQUE를 걸지 않는다. 이메일은 한 사람에게만 속한다.
CREATE_CONTACTS = """
CREATE TABLE IF NOT EXISTS contacts (
    id BIGSERIAL PRIMARY KEY,
    name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
)
"""
CREATE_NAME_INDEX = "CREATE INDEX IF NOT EXISTS contacts_name_idx ON contacts (name)"


class PgContactRepository:
    """ContactRepository 포트의 PostgreSQL 구현. 커넥션은 공통 풀에서 빌려 쓴다."""

    def __init__(self, db: DatabaseManager):
        self._db = db

    async def setup(self) -> None:
        async with self._db.pool.connection() as conn:
            await conn.execute(CREATE_CONTACTS)
            await conn.execute(CREATE_NAME_INDEX)

    async def find_by_name(self, name: str) -> list[Contact]:
        async with self._db.pool.connection() as conn:
            cur = await conn.execute("SELECT name, email FROM contacts WHERE name = %s ORDER BY id", (name,))
            rows = await cur.fetchall()
        return [Contact(row[0], EmailAddress(row[1])) for row in rows]

    async def add(self, contact: Contact) -> None:
        # shortcut: 같은 이메일이 다른 이름으로 이미 있으면 덮어쓰지 않고 넘어간다. 실제 서비스라면 사람에게 확인한다.
        async with self._db.pool.connection() as conn:
            await conn.execute(
                "INSERT INTO contacts (name, email) VALUES (%s, %s) ON CONFLICT (email) DO NOTHING",
                (contact.name, contact.email.value),
            )

    async def change_email(self, name: str, email: EmailAddress) -> None:
        async with self._db.pool.connection() as conn:
            await conn.execute("UPDATE contacts SET email = %s WHERE name = %s", (email.value, name))
```

### 2. `tests/conftest.py` — 새 파일

```py
import asyncio


def pytest_asyncio_loop_factories(config, item):
    # 윈도우의 기본 루프(Proactor)로는 psycopg 비동기 연결을 열 수 없어서, 테스트를 모두 Selector 루프로 돌린다.
    # Selector는 모든 OS에서 동작하니 OS를 가리지 않고 돌려준다.
    return {"selector": asyncio.SelectorEventLoop}
```

### 3. `tests/pg_test_db.py` — 새 파일

함수 이름을 `test_`로 시작하지 않는다. pytest가 테스트로 착각해서 실행한다.

```py
"""테스트 전용 PostgreSQL DB. 앱이 쓰는 voice_mail DB는 건드리지 않는다."""
import os
import psycopg
from psycopg import sql
from common.config import get_settings

TEST_DB_NAME = "voice_mail_test"


def _base(url: str) -> str:
    return url.replace("postgresql+psycopg://", "postgresql://").rsplit("/", 1)[0]


def pg_test_url() -> str:
    url = os.getenv("TEST_DATABASE_URL") or f"{_base(get_settings().database_url)}/{TEST_DB_NAME}"
    # 실수로 앱 DB를 가리키면 테스트가 데이터를 지우므로 바로 멈춘다.
    if url.replace("postgresql+psycopg://", "postgresql://") == get_settings().database_url.replace("postgresql+psycopg://", "postgresql://"):
        raise RuntimeError("TEST_DATABASE_URL이 앱 DATABASE_URL과 같습니다. 테스트 전용 DB를 쓰세요.")
    return url


async def ensure_test_database(url: str) -> None:
    """같은 서버의 기본 DB(postgres)에 접속해 테스트 DB가 없으면 만든다."""
    name = url.rsplit("/", 1)[1]
    # CREATE DATABASE는 트랜잭션 안에서 실행할 수 없어 autocommit으로 연결한다.
    async with await psycopg.AsyncConnection.connect(f"{_base(url)}/postgres", autocommit=True) as conn:
        found = await (await conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,))).fetchone()
        if not found:
            await conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
```

### 4. `tests/test_stage4_postgres.py` — 새 파일

DB가 꺼져 있으면 이 파일의 테스트만 건너뛴다(`pytest.skip`). 두 번째 테스트는 그래프를 **새로 compile**해서 이력을 읽는다. 서버를 재시작한 것과 같은 상황이다.

```py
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

    await repo.add(Contact("김민수", EmailAddress("minsu@example.com")))
    await repo.add(Contact("김민수", EmailAddress("minsu@example.com")))   # 같은 이메일은 한 번만
    await repo.change_email("김민수", EmailAddress("minsu.kim@example.com"))

    found = await repo.find_by_name("김민수")
    assert [c.email.value for c in found] == ["minsu.kim@example.com"]
    assert await repo.find_by_name("없는사람") == []


async def test_history_survives_new_graph_instance(db):
    """그래프를 새로 compile해도(서버 재시작과 같다) 같은 thread_id의 이력을 DB에서 읽는다."""
    repo = PgContactRepository(db)
    await repo.setup()
    facts = MailFacts("이영희", "younghee@example.com", "견적서 요청", None)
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
    assert [c.email.value for c in await repo.find_by_name("이영희")] == ["younghee@example.com"]
```

### 5. `scripts/run_pipeline.py` — 전체 교체

체크포인터와 주소록을 PostgreSQL로 바꾸고, `thread_id`를 두 번째 인자로 받는다.

```py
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
```

### 6. `scripts/show_history.py` — 새 파일

이력만 읽으므로 노드에 넣을 어댑터는 `None`이다. 그래도 그래프 모양(어떤 노드가 있는지)은 알아야 해서 compile은 한다.

```py
"""다른 프로세스에서 thread_id 하나의 실행 이력을 DB에서 읽는다. 재시작해도 남아 있는지 확인하는 용도."""
import asyncio
import sys
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from common.config import get_settings
from common.database import DatabaseManager
from common.logger import setup_logging
from voice_mail.infrastructure.langgraph.nodes import VoiceMailNodes
from voice_mail.infrastructure.langgraph.workflow import build_workflow_graph

db_manager = DatabaseManager(get_settings())


async def main(thread_id: str) -> None:
    await db_manager.initialize()
    try:
        # 이력만 읽으므로 노드에 넣을 어댑터는 필요 없다.
        graph = build_workflow_graph(VoiceMailNodes(None, None, None, None)).compile(
            checkpointer=AsyncPostgresSaver(db_manager.pool)
        )
        config = {"configurable": {"thread_id": thread_id}}
        async for snapshot in graph.aget_state_history(config):  # 최신 것부터 나온다
            step = snapshot.metadata.get("step")
            print(f"step={step:>2} next={snapshot.next} status={snapshot.values.get('status')} score={snapshot.values.get('quality_score')}")
    finally:
        await db_manager.close()


if __name__ == "__main__":
    setup_logging(get_settings().logging_mode)
    asyncio.run(main(sys.argv[1]), loop_factory=asyncio.SelectorEventLoop)
```

## 확인하기

**1. 테스트.** DB 컨테이너가 켜져 있어야 DB 테스트 2개가 실제로 돈다.

```powershell
uv run pytest
```

```text
10 passed
```

`8 passed, 2 skipped`가 나오면 DB에 연결하지 못한 것이다. `docker compose ps`로 컨테이너가 `healthy`인지 본다.

**2. 실제 처리.** `thread_id`는 처음 쓰는 값으로 준다.

```powershell
$env:PYTHONPATH = "src"; uv run python scripts/run_pipeline.py data/samples/memo1.wav stage4-demo
```

검증 때 나온 결과다(전사는 실행할 때마다 다를 수 있다).

```text
transcript: 김민수님께 메일 보내줘 이메일은 minso.kim@example.com이고 12월 7일 오후 3시까지 회의 안건을 보내 달라고 정중하게 요청해줘
recipient_name: 김민수
recipient_email: minso.kim@example.com
contact_action: CREATED
subject: 회의 안건 전달 요청드립니다
quality_score: 5
status: SENT
```

**3. 다른 프로세스에서 이력 읽기.** 위 명령이 끝난 뒤 새로 실행한다. 프로세스가 바뀌어도 이력이 남아 있으면 성공이다.

```powershell
$env:PYTHONPATH = "src"; uv run python scripts/show_history.py stage4-demo
```

```text
step= 4 next=() status=SENT score=5
step= 3 next=('send_email',) status=None score=5
step= 2 next=('critique_draft',) status=None score=None
step= 1 next=('sync_contacts',) status=None score=None
step= 0 next=('process_audio',) status=None score=None
step=-1 next=('__start__',) status=None score=None
```

최신 것부터 나온다. `next`는 "이 시점 다음에 실행할 노드"다. `step=-1`은 입력을 받기 직전, `step=4`는 모두 끝난 뒤다.

**4. 주소록 재사용.** 다른 `thread_id`로 한 번 더 돌린다.

```powershell
$env:PYTHONPATH = "src"; uv run python scripts/run_pipeline.py data/samples/memo1.wav stage4-demo-2
```

전사된 이메일이 첫 번째와 같으면 `contact_action: MATCHED`가 나온다. 다르게 전사되면 `UPDATED`가 나온다. 검증 때는 `UPDATED`가 나왔다(개념 노트 마지막 항목).

## 자주 막히는 곳

| 증상 | 원인 | 해결 |
| --- | --- | --- |
| `Psycopg cannot use the 'ProactorEventLoop'` | 스크립트에 `loop_factory`가 없거나 `conftest.py`가 없다. | 스크립트 마지막 줄과 `tests/conftest.py`를 확인한다. |
| 연결이 오류 없이 멈춘다 | `DATABASE_URL`에 `localhost`를 썼다. | `127.0.0.1`로 바꾼다(0단계). |
| `8 passed, 2 skipped` | DB 컨테이너가 꺼져 있다. | `docker compose up -d` 후 다시 돌린다. |
| `show_history.py`가 아무것도 출력하지 않는다 | `thread_id` 철자가 다르다. | `run_pipeline.py`에 준 값과 똑같이 준다. |
| `relation "contacts" does not exist` | `setup()`을 부르지 않았다. | `run_pipeline.py`에서 `await contacts.setup()`을 확인한다. |
| `uv run pytest` 뒤에 앱 주소록이 비었다 | 테스트 fixture가 `DatabaseManager(get_settings())`(앱 DB)로 연결했다. | `get_settings().model_copy(update={"database_url": pg_test_url()})`처럼 테스트 DB 주소로 바꿔 넘긴다. |
| `RuntimeError: DB 풀이 열리지 않았습니다.` | `db_manager.initialize()` 전에 풀을 썼다. | `initialize()`를 가장 먼저 부른다. |
