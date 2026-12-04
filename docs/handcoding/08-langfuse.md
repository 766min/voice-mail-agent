# 8단계. 챌린지: Langfuse 추적

> **완료 기준:** `uv run pytest`가 누적 24개 통과한다. `.env`에 Langfuse 키를 넣고 음성 메일을 한 건 처리하면 Langfuse 화면(`http://127.0.0.1:3000`)의 **Sessions**에 `thread_id` 이름의 세션이 생기고, 그 안의 트레이스에 노드(`process_audio` → `sync_contacts` → `critique_draft` → … → `send_email`)와 모델 호출이 단계별로 보인다. 키가 없으면 지금처럼 추적 없이 돈다.

## 이 단계의 문제

- 3단계부터 실제 모델이 끼었다. 점수가 왜 2점인지, 보완을 몇 번 했는지, 어느 호출이 느렸는지 지금은 로그를 뒤져야 한다.
- 4단계 이력 API는 "어느 노드 다음에 어떤 상태였나"만 알려 준다. 모델에 **무엇을 보냈고 무엇을 받았는지**, 토큰과 시간은 안 남는다.
- Langfuse를 붙이면 한 요청의 노드 실행과 모델 호출이 나무 모양으로 남는다. 같은 `thread_id`로 묶어 두면 10단계 승인처럼 실행이 두 번으로 나뉘어도 한 세션에서 이어 볼 수 있다.

```mermaid
flowchart LR
    E[엔진 run] -->|config.callbacks| H[Langfuse CallbackHandler]
    E -->|config.metadata<br/>langfuse_session_id = thread_id<br/>langfuse_tags| H
    H -->|백그라운드 전송| LF[(Langfuse :3000)]
    L[lifespan 종료] -->|get_client().shutdown()| LF
```

## 개념 노트

### 콜백은 config에 실어 보내면 노드 안의 모델 호출까지 따라간다

교안: Ch5 [5장 1강 Langfuse 연동](https://app.notion.com/p/4aad7350d192827aaf5b81cae4676282), [실습1](https://app.notion.com/p/aa1d7350d1928352826e018a6c4a0a53)의 `observability.py`와 엔진

- 교안 실습1처럼 `ainvoke(입력, config)`의 `config`에 `"callbacks": [handler]`를 넣는다. LangGraph는 이 config를 노드 실행과 그 안의 LangChain 모델 호출에 넘겨준다. 그래서 어댑터(`LlmMailWriter` 등)는 Langfuse를 몰라도 호출이 기록된다.
- 세션과 태그는 `"metadata"`의 약속된 키로 준다. 설치된 langfuse 5.3.0의 `CallbackHandler`가 `metadata["langfuse_session_id"]`를 세션으로, `metadata["langfuse_tags"]`(리스트)를 태그로 읽는다(`langfuse/langchain/CallbackHandler.py` 478~500행).
- 핸들러는 **실행할 때마다 새로** 만든다. 교안 실습1도 요청마다 `get_langfuse_handler()`를 부른다. 그래서 엔진은 핸들러가 아니라 콜백 목록을 만드는 함수(`callbacks_factory`)를 받는다. 0단계 `get_langfuse_callback()`은 추적이 켜져 있으면 `[CallbackHandler()]`, 꺼져 있으면 `[]`를 돌려준다. 엔진은 빈 목록이면 콜백과 메타데이터를 붙이지 않는다.
- 조회(`aget_state`, `aget_state_history`)에는 콜백을 붙이지 않는다. 모델을 부르지 않으니 남길 것이 없다.

### 엔진은 Langfuse를 모른다

- 엔진이 받는 것은 LangChain의 `BaseCallbackHandler`를 만드는 함수다. Langfuse를 고르는 일은 wiring이 한다.
- 그래서 테스트는 호출을 기록만 하는 `RecordingTracer`를 끼워 "노드 이름, 세션 id, 태그가 넘어갔는지"를 Langfuse 서버 없이 확인한다.

### 키가 없으면 끈다, 빈 문자열도 끈다 (교안에 없는 내용)

- 설치 소스(`langfuse/_client/client.py` 377~392행)를 보면 SDK는 키가 **`None`일 때만** 스스로 꺼진다. `.env`에 `LANGFUSE_PUBLIC_KEY=""`처럼 빈 값이 있으면 켜진 채로 전송을 시도하다 인증 오류가 난다.
- 그래서 0단계 `common/observability.py`의 `init_langfuse()`는 두 키가 모두 비어 있지 않을 때만 클라이언트를 만들고 모듈 변수 `_enabled`를 `True`로 둔다. 이 값은 **실행할 때** 확인하므로, wiring은 조건 없이 `get_langfuse_callback`을 넘겨도 된다. wiring 모듈이 import되는 시점에는 아직 `init_langfuse()`(lifespan)가 불리기 전이라, import 시점에 켜졌는지 판단하면 항상 꺼진 것으로 보인다. `init_langfuse()`는 키를 `Langfuse(...)` 생성자에 직접 넘긴다. pydantic-settings는 `.env` 값을 `os.environ`에 올리지 않아서, SDK가 환경변수에서 키를 찾지 못하기 때문이다.

### 앱이 끝날 때 `shutdown()`

- Langfuse SDK는 트레이스를 모아 두었다가 백그라운드에서 보낸다. 프로세스가 그냥 끝나면 마지막 몇 개가 사라질 수 있다.
- Langfuse 문서는 종료 전에 `shutdown()`(또는 `flush()`)을 부르라고 한다([LangChain 연동](https://langfuse.com/integrations/frameworks/langchain)). 교안 실습1에는 이 처리가 없다. 여기서는 lifespan 종료 쪽 `shutdown_infrastructure()`에서 `shutdown_langfuse()`를 부른다. `_enabled`가 아니면 아무것도 하지 않는다. 키 없이 `get_client()`를 부르면 빈 클라이언트를 새로 만들면서 인증 경고를 찍기 때문이다(검증 중 확인).

## 코드

### 1. `src/voice_mail/infrastructure/langgraph/engine.py` — 전체 교체

`callbacks_factory` 인자와 `_run_config`가 추가됐고, `run`이 `_run_config`를 쓴다.

```py
from collections.abc import Callable
from langchain_core.callbacks import BaseCallbackHandler
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import StateGraph
from voice_mail.domain.service.workflow_service import HistoryEntry, MailResult


def to_result(thread_id: str, values: dict) -> MailResult:
    return MailResult(
        thread_id=thread_id,
        status=values.get("status"),
        transcript=values.get("transcript"),
        recipient_name=values.get("recipient_name"),
        recipient_email=values.get("recipient_email"),
        contact_action=values.get("contact_action"),
        subject=values.get("subject"),
        body=values.get("body"),
        quality_score=values.get("quality_score"),
        quality_passed=values.get("quality_passed"),
        iteration_count=values.get("iteration_count", 0),
    )


class LangGraphVoiceMailEngine:
    """VoiceMailWorkflow 포트의 LangGraph 구현.

    풀은 앱이 시작된 뒤(lifespan)에 열리므로, 체크포인터와 compile은 처음 쓸 때 한 번만 한다.
    callbacks_factory를 주면 그래프를 실행할 때마다 추적 콜백(Langfuse 등) 목록을 새로 받아 붙인다.
    """

    def __init__(
        self,
        builder: StateGraph,
        checkpointer_factory: Callable[[], BaseCheckpointSaver],
        callbacks_factory: Callable[[], list[BaseCallbackHandler]] | None = None,
    ):
        self._builder = builder
        self._checkpointer_factory = checkpointer_factory
        self._callbacks_factory = callbacks_factory
        self._app = None

    def _graph(self):
        if self._app is None:
            self._app = self._builder.compile(checkpointer=self._checkpointer_factory())
        return self._app

    @staticmethod
    def _config(thread_id: str) -> dict:
        return {"configurable": {"thread_id": thread_id}}

    def _run_config(self, thread_id: str, tags: list[str]) -> dict:
        """실행용 config. 조회(aget_state)에는 추적이 필요 없어 _config를 그대로 쓴다."""
        config = self._config(thread_id)
        callbacks = self._callbacks_factory() if self._callbacks_factory else []
        if callbacks:   # 추적이 꺼져 있으면 빈 목록이 온다
            config["callbacks"] = callbacks
            # CallbackHandler가 읽는 약속된 키. 같은 thread_id의 실행들이 한 세션으로 묶인다.
            config["metadata"] = {"langfuse_session_id": thread_id, "langfuse_tags": tags}
        return config

    async def exists(self, thread_id: str) -> bool:
        snapshot = await self._graph().aget_state(self._config(thread_id))
        return snapshot.created_at is not None  # 저장된 체크포인트가 없으면 None

    async def run(self, thread_id: str, audio_path: str) -> MailResult:
        start = {"thread_id": thread_id, "audio_path": audio_path, "iteration_count": 0}
        values = await self._graph().ainvoke(start, self._run_config(thread_id, ["voice-mail", "process"]))
        return to_result(thread_id, values)

    async def latest(self, thread_id: str) -> MailResult | None:
        snapshot = await self._graph().aget_state(self._config(thread_id))
        if snapshot.created_at is None:
            return None
        return to_result(thread_id, snapshot.values)

    async def history(self, thread_id: str) -> list[HistoryEntry]:
        return [
            HistoryEntry(
                step=s.metadata.get("step", -1),
                next_nodes=tuple(s.next),
                status=s.values.get("status"),
                quality_score=s.values.get("quality_score"),
                created_at=s.created_at,
            )
            async for s in self._graph().aget_state_history(self._config(thread_id))
        ]
```

### 2. `src/wiring/voice_mail.py` — 전체 교체

엔진에 `callbacks_factory=get_langfuse_callback`을 넘긴다.

```py
from fastapi import FastAPI
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from common.config import get_settings
from common.database import DatabaseManager
from common.llm import get_audio_llm, get_llm
from common.observability import get_langfuse_callback
from voice_mail.application.service import VoiceMailApplicationService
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
    writer=LlmMailWriter(get_llm()),
    contacts=contact_repository,
    sender=McpMailSender(settings.mcp_server_url),
)
engine = LangGraphVoiceMailEngine(
    build_workflow_graph(nodes),
    checkpointer_factory=lambda: AsyncPostgresSaver(db_manager.pool),
    # 실행할 때마다 부른다. Langfuse가 꺼져 있으면 빈 목록이라 추적 없이 돈다.
    callbacks_factory=get_langfuse_callback,
)
service = VoiceMailApplicationService(engine, LocalAudioStorage(settings.upload_dir))


def wire_voice_mail_dependencies(app: FastAPI) -> None:
    app.dependency_overrides[provide_voice_mail_service] = lambda: service
```

### 3. `src/wiring/__init__.py` — 전체 교체

시작할 때 `init_langfuse()`, 종료할 때 `shutdown_langfuse()`를 부른다.

```py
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
```

### 4. `tests/test_stage8_tracing.py` — 새 파일

```py
from fakes import FakeTranscriber, RecordingMailSender, ScriptedMailWriter
from langchain_core.callbacks import BaseCallbackHandler
from langgraph.checkpoint.memory import InMemorySaver
from voice_mail.domain.mail import Contact, EmailAddress, MailFacts
from voice_mail.infrastructure.langgraph.engine import LangGraphVoiceMailEngine
from voice_mail.infrastructure.langgraph.nodes import VoiceMailNodes
from voice_mail.infrastructure.langgraph.workflow import build_workflow_graph
from voice_mail.infrastructure.memory.contact_repository import InMemoryContactRepository


class RecordingTracer(BaseCallbackHandler):
    """Langfuse CallbackHandler 대신 끼워서, 그래프가 넘겨주는 실행 정보를 기록한다."""

    def __init__(self):
        self.chains: list[tuple[str | None, dict, list]] = []

    def on_chain_start(self, serialized, inputs, *, metadata=None, tags=None, name=None, **kwargs):
        self.chains.append((name or kwargs.get("run_name"), metadata or {}, tags or []))


def make_engine(callbacks_factory):
    contacts = InMemoryContactRepository([Contact("김민수", EmailAddress("minsu@example.com"))])
    facts = MailFacts("김민수", None, "회의 안건 요청", "12월 7일 오후 3시")
    nodes = VoiceMailNodes(FakeTranscriber("전사문"), ScriptedMailWriter(facts, [4]), contacts, RecordingMailSender())
    return LangGraphVoiceMailEngine(build_workflow_graph(nodes), InMemorySaver, callbacks_factory)


async def test_run_attaches_tracer_with_session_and_tags():
    tracers: list[RecordingTracer] = []

    def factory():
        tracers.append(RecordingTracer())
        return [tracers[-1]]

    engine = make_engine(factory)
    await engine.run("trace-1", "memo.wav")
    await engine.history("trace-1")   # 조회는 추적하지 않는다

    assert len(tracers) == 1          # 실행 한 번에 핸들러 하나
    names = [name for name, _, _ in tracers[0].chains]
    assert {"process_audio", "sync_contacts", "critique_draft", "send_email"} <= set(names)
    _, metadata, _ = tracers[0].chains[0]
    assert metadata["langfuse_session_id"] == "trace-1"
    assert metadata["langfuse_tags"] == ["voice-mail", "process"]


async def test_no_tracer_still_runs():
    engine = make_engine(lambda: [])   # Langfuse 키가 없을 때 get_langfuse_callback()이 돌려주는 값
    result = await engine.run("trace-2", "memo.wav")
    assert result.status == "SENT"
```

## 확인하기

### 테스트

```powershell
uv run pytest
```

```text
24 passed
```

### Langfuse 화면에서 보기

1. `http://127.0.0.1:3000`에 로그인한다. 프로젝트를 하나 만들고 **Settings → API Keys**에서 키 한 쌍을 만든다.
2. `.env`에 넣는다(키 값은 화면에만 한 번 보인다).

   ```text
   LANGFUSE_PUBLIC_KEY="pk-lf-..."
   LANGFUSE_SECRET_KEY="sk-lf-..."
   LANGFUSE_BASE_URL="http://127.0.0.1:3000"
   ```

3. MCP 서버와 앱을 다시 띄우고 음성 메일을 한 건 처리한다.
4. Langfuse의 **Sessions**에서 방금 쓴 `thread_id`를 연다. 트레이스 하나에 `LangGraph` 아래로 노드들이 순서대로 있고, `process_audio` 안에 전사·추출 모델 호출이, `critique_draft` 안에 검수 호출이 있다. 태그 `voice-mail`, `process`가 붙어 있다.

> 검증 기록: 테스트(가짜 추적기로 세션·태그·노드 이름 전달 확인)는 통과했다. 검증 환경에 Langfuse 키가 없어 실제 Langfuse 화면 확인은 아직 못 했다. 키를 넣은 뒤 위 4번을 확인하면 된다.

## 자주 막히는 곳

| 증상 | 원인 | 해결 |
| --- | --- | --- |
| 세션 목록이 비어 있음 | 키가 비어 있어 추적이 꺼짐 | `.env`의 두 키 확인 후 앱 재시작 |
| 로그에 `401` 또는 인증 오류 | 키가 다른 프로젝트 것이거나 `LANGFUSE_BASE_URL`이 다른 서버 | 키를 만든 Langfuse 주소와 `LANGFUSE_BASE_URL`을 맞추기 |
| 트레이스는 있는데 세션으로 안 묶임 | `metadata` 키 이름 오타 | 정확히 `langfuse_session_id`, `langfuse_tags` |
| 마지막 요청만 안 보임 | 종료 전에 전송이 끝나지 않음 | lifespan 종료에서 `shutdown()`이 불리는지 확인. 스크립트라면 끝에 `get_client().shutdown()` |
| `LANGFUSE_HOST` 경고 | 예전 변수 이름 | `LANGFUSE_BASE_URL`로 (0단계 참고) |
