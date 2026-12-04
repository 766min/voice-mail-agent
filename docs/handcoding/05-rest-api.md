# 5단계. REST API로 열기

> **완료 기준:** `uv run pytest`가 누적 17개 통과한다. 서버를 띄우고 curl로 보내면 정상 처리는 200, 같은 `thread_id` 재사용은 409, 없는 이력은 404, 5 MiB 초과는 413, WAV가 아니면 415, 이상한 `thread_id`는 400이 나온다.

## 이 단계의 문제

지금은 스크립트로만 실행할 수 있다. 사용자나 다른 프로그램이 요청을 보낼 방법이 없다. 이번 단계에서는 FastAPI로 문을 연다. 그런데 문을 열면 새로운 문제가 생긴다.

1. **아무 파일이나 들어온다.** mp3, 100 MB 파일, `thread_id`에 `../../` 같은 경로 문자가 들어올 수 있다.
2. **실패 이유를 알려 줘야 한다.** 모델 서버가 죽었는지, 파일이 잘못됐는지, 이미 쓴 `thread_id`인지 클라이언트가 구분할 수 있어야 한다.
3. **라우터가 LangGraph를 직접 부르면 안 된다.** 그러면 그래프 구조가 바뀔 때마다 API 코드도 바뀐다.

그래서 교안 실습1과 같은 4층 구조를 완성한다.

```mermaid
flowchart TB
    R["presentation<br/>router.py: 파일 받기, 응답 모양"] --> S["application<br/>service.py: 검사 → 저장 → 실행"]
    S --> WP[["domain<br/>VoiceMailWorkflow 포트"]]
    S --> SP[["domain<br/>AudioStorage 포트"]]
    S --> RULE["domain<br/>audio.py: thread_id·WAV 규칙"]
    E["infrastructure<br/>LangGraphVoiceMailEngine"] -. 구현 .-> WP
    L["infrastructure<br/>LocalAudioStorage"] -. 구현 .-> SP
    W["wiring<br/>플러그 꽂기"] --> E
    W --> L
    W --> R
```

## 개념 노트

### 층마다 아는 것이 다르다

교안: Ch5 [실습1](https://app.notion.com/p/aa1d7350d1928352826e018a6c4a0a53)의 `application/service.py`, `presentation/dependencies.py`, `wiring/`

| 층 | 이 단계의 파일 | 아는 것 | 모르는 것 |
| --- | --- | --- | --- |
| domain | `audio.py`, `errors.py`, `workflow_service.py` | 규칙(5 MiB, WAV 머리글, `thread_id` 형식), 실패 이유, 엔진 포트 | FastAPI, LangGraph, 파일 시스템 |
| application | `service.py` | 순서: 검사 → 중복 확인 → 저장 → 실행 | HTTP 상태 코드, LangGraph |
| infrastructure | `engine.py`, `local_audio_storage.py` | LangGraph, 체크포인터, 디스크 | HTTP |
| presentation | `router.py`, `error_handlers.py` | URL, 업로드 형식, 오류 코드 → HTTP 상태 | LangGraph |
| wiring | `wiring/voice_mail.py` | 어떤 어댑터를 꽂을지 | — |

- **엔진도 포트 뒤에 둔다.** 응용 서비스는 `VoiceMailWorkflow` 포트(`exists`, `run`, `history`)만 안다. 교안 실습1의 `PlannerWorkflowEngine` 포트와 같은 방식이다. 그래서 테스트에서는 같은 엔진에 `InMemorySaver`를 꽂는다.
- **결과도 LangGraph 상태를 그대로 넘기지 않는다.** 엔진이 상태 딕셔너리를 `MailResult` 값으로 바꿔 돌려준다. 상태에 칸이 늘어도 API 응답은 안 바뀐다.

### 오류는 도메인에서 이름만 붙이고, HTTP 번호는 presentation에서 붙인다

교안: Ch5 [실습1](https://app.notion.com/p/aa1d7350d1928352826e018a6c4a0a53)의 `SharedException`, Ch4 [6장 1강 오류와 예외 처리](https://app.notion.com/p/496d7350d192836eb7408156eb86f6d8)

- 교안 실습1은 엔진(infrastructure)에서 `BadRequestException`을 바로 던진다. 그런데 `SharedException`(이 프로젝트에서는 `common/exceptions.py`의 `AppException`)은 `fastapi.status`를 import한다. 응용 서비스가 이걸 던지면 응용 서비스가 FastAPI를 알게 된다.
- 그래서 **도메인에 실패 이유만** 둔다(`domain/errors.py`: `DuplicateThread`, `AudioTooLarge`, …). 각 오류는 `code` 문자열만 갖는다.
- **HTTP 번호로 바꾸는 표**(`HTTP_STATUS`)는 `presentation/error_handlers.py`에 둔다. FastAPI의 `exception_handler`가 `VoiceMailError`를 받아 `APIResponse.fail`로 바꾼다.
- 공통 처리기(0단계의 `register_exception_handlers`)는 그대로 둔다. 422(입력 누락)와 500(예상 못 한 오류)은 거기서 처리한다. Starlette는 예외 클래스의 상속 순서(MRO)를 따라 가장 가까운 처리기를 고르므로 `VoiceMailError`가 `Exception` 처리기보다 먼저 잡힌다([Starlette 예외 문서](https://www.starlette.io/exceptions/)).

### 모델 실패는 어댑터가 포트의 약속으로 바꾼다

- OpenAI는 `openai.APIError`, Gemini는 `google.genai.errors.ServerError`처럼 공급자마다 예외 종류가 다르다.
- 3단계 어댑터를 고쳐서 모델 호출을 `try/except`로 감싸고, 어떤 예외든 `ModelUnavailable`로 바꿔 던진다. 구조화 출력 검증 실패도 여기에 들어간다.
- 그래서 위층은 공급자를 몰라도 "모델 실패면 502"만 알면 된다.
- **검증 중 실제로 겪었다.** 서버 확인 첫 요청에서 Gemini가 `503 UNAVAILABLE`("This model is currently experiencing high demand")을 계속 돌려줬다. `langchain-google-genai`가 기본 6회까지 재시도한 뒤 실패했고(설치 소스 `_common.py`의 `max_retries` 기본값), API는 502 `MODEL_UNAVAILABLE`로 답했다.

### 업로드를 믿지 않는다 (신뢰 경계)

- **크기:** `audio.read(MAX_AUDIO_BYTES + 1)`로 한도보다 1바이트만 더 읽는다. 다 읽혔으면 한도 초과다.
- **형식:** 확장자나 `Content-Type`은 클라이언트가 마음대로 붙일 수 있다. 그래서 파일 앞 12바이트를 직접 본다. WAV는 `RIFF`, 4바이트 크기, `WAVE` 순서로 시작한다([WAVE 형식 설명](https://www.mmsp.ece.mcgill.ca/Documents/AudioFormats/WAVE/WAVE.html)).
- **`thread_id`:** 업로드 파일 이름(`<thread_id>.wav`)에도 쓰인다. `../`가 들어가면 다른 폴더에 파일을 쓸 수 있으므로 `[A-Za-z0-9_-]{1,64}`만 허용한다.
- 한계도 있다. Starlette는 라우터가 받기 전에 업로드 전체를 임시 파일에 먼저 받는다. 정말 큰 파일을 아예 받지 않으려면 앞단(프록시)에서 요청 크기를 막아야 한다. 이 프로젝트 범위에서는 하지 않는다.

### 실패한 `thread_id`는 다시 못 쓴다

- 모델 실패로 중간에 멈춘 스레드도 체크포인트가 남는다. 그래서 같은 `thread_id`로 다시 보내면 409다.
- 이건 일부러 고른 동작이다. 이력 API로 "어디서 멈췄는지" 볼 수 있고, 다시 처리하려면 새 `thread_id`를 쓴다.
- LangGraph는 멈춘 지점부터 이어서 돌리는 기능도 있다(같은 `thread_id`로 입력 없이 `ainvoke(None, config)`). 이 프로젝트에서는 쓰지 않는다.

### 그래프는 처음 쓸 때 한 번만 compile한다

- 커넥션 풀은 앱이 시작된 뒤(lifespan)에 열린다. 그런데 `wiring/voice_mail.py`는 그보다 먼저, import될 때 실행된다.
- 그래서 엔진은 체크포인터를 바로 만들지 않고 **만드는 함수**(`checkpointer_factory`)를 받아 둔다. 첫 요청 때 체크포인터를 만들고 compile한 뒤 재사용한다.
- 교안 실습1은 요청마다 커넥션을 빌려 compile한다. 4단계에서 본 것처럼 체크포인터가 풀을 직접 받으므로 그럴 필요가 없다.

### 윈도우에서 uvicorn은 Selector 루프로 띄운다 (교안에 없는 내용)

- 설치된 uvicorn 0.55의 소스(`uvicorn/loops/asyncio.py`)를 보면, 윈도우에서는 `--reload` 없이 띄울 때 **Proactor 루프**를 쓴다. 그러면 psycopg 비동기 연결이 안 된다.
- `--loop` 옵션에 `모듈:이름` 문자열을 주면 그 루프 팩토리를 쓴다(`uvicorn/config.py`의 `get_loop_factory`). 그래서 `--loop asyncio:SelectorEventLoop`을 준다.

## 코드

### 1. `src/voice_mail/domain/errors.py` — 새 파일

```py
"""유스케이스가 실패하는 이유. HTTP를 모르고 code 문자열만 갖는다. HTTP 상태로 바꾸는 일은 presentation이 한다."""


class VoiceMailError(Exception):
    code = "VOICE_MAIL_ERROR"


class InvalidThreadId(VoiceMailError):
    code = "INVALID_THREAD_ID"


class ThreadNotFound(VoiceMailError):
    code = "THREAD_NOT_FOUND"


class DuplicateThread(VoiceMailError):
    code = "DUPLICATE_THREAD"


class AudioTooLarge(VoiceMailError):
    code = "AUDIO_TOO_LARGE"


class UnsupportedAudio(VoiceMailError):
    code = "UNSUPPORTED_AUDIO"


class ModelUnavailable(VoiceMailError):
    """모델 호출 실패. LLM 어댑터가 공급자별 예외를 이것으로 바꿔 던진다."""
    code = "MODEL_UNAVAILABLE"
```

### 2. `src/voice_mail/domain/audio.py` — 새 파일

```py
import re
from voice_mail.domain.errors import AudioTooLarge, InvalidThreadId, UnsupportedAudio

MAX_AUDIO_BYTES = 5 * 1024 * 1024
# thread_id는 업로드 파일 이름에도 쓰이므로 경로 문자(/, \, ..)가 들어갈 수 없게 막는다.
THREAD_ID_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,64}")


def check_thread_id(thread_id: str) -> None:
    if not THREAD_ID_PATTERN.fullmatch(thread_id):
        raise InvalidThreadId("thread_id는 영문·숫자·_·- 로 1~64자여야 합니다.")


def check_wav(data: bytes) -> None:
    """WAV 파일은 'RIFF' 4바이트, 크기 4바이트, 'WAVE' 4바이트로 시작한다."""
    if len(data) > MAX_AUDIO_BYTES:
        raise AudioTooLarge("음성 파일은 5 MiB 이하여야 합니다.")
    if len(data) < 12 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise UnsupportedAudio("WAV 파일만 받습니다.")
```

### 3. `src/voice_mail/domain/service/ports.py` — 전체 교체

맨 아래에 `AudioStorage` 포트가 추가됐다.

```py
from typing import Protocol, runtime_checkable
from voice_mail.domain.mail import Contact, DraftReview, EmailAddress, EmailDraft, MailFacts

@runtime_checkable
class AudioTranscriber(Protocol):
    """음성 파일을 한국어 전사문으로 바꾸는 포트"""
    async def transcribe(self, audio_path: str) -> str: ...

@runtime_checkable
class MailWriter(Protocol):
    """전사문에서 사실을 뽑고, 초안을 쓰고, 검수·보완하는 포트"""
    async def extract(self, transcript: str) -> tuple[MailFacts, EmailDraft]: ...

    async def critique(self, facts: MailFacts, draft: EmailDraft) -> DraftReview: ...

    async def refine(self, facts: MailFacts, draft: EmailDraft, review: DraftReview) -> EmailDraft: ...

@runtime_checkable
class ContactRepository(Protocol):
    """주소록 저장소 포트"""
    async def find_by_name(self, name: str) -> list[Contact]: ...

    async def add(self, contact: Contact) -> None: ...

    async def change_email(self, name: str, email: EmailAddress) -> None: ...

@runtime_checkable
class MailSender(Protocol):
    """메일 발송 포트 (7단계에서 MCP 도구로 바뀐다)"""
    async def send(self, thread_id: str, to: str, subject: str, body: str) -> str: ...

@runtime_checkable
class AudioStorage(Protocol):
    """업로드한 음성을 저장하고 그래프가 읽을 경로를 돌려주는 포트"""
    async def save(self, thread_id: str, data: bytes) -> str: ...
```

### 4. `src/voice_mail/domain/service/workflow_service.py` — 새 파일

```py
from dataclasses import dataclass
from typing import Protocol, runtime_checkable


@dataclass(frozen=True)
class MailResult:
    """그래프 실행 결과를 응용 서비스에 넘기는 값. LangGraph 상태를 그대로 노출하지 않는다."""
    thread_id: str
    status: str | None
    transcript: str | None
    recipient_name: str | None
    recipient_email: str | None
    contact_action: str | None
    subject: str | None
    body: str | None
    quality_score: int | None
    quality_passed: bool | None
    iteration_count: int


@dataclass(frozen=True)
class HistoryEntry:
    step: int
    next_nodes: tuple[str, ...]
    status: str | None
    quality_score: int | None
    created_at: str | None


@runtime_checkable
class VoiceMailWorkflow(Protocol):
    """워크플로 엔진 포트. 응용 서비스는 LangGraph를 모르고 이 약속만 안다."""

    async def exists(self, thread_id: str) -> bool: ...

    async def run(self, thread_id: str, audio_path: str) -> MailResult: ...

    async def history(self, thread_id: str) -> list[HistoryEntry]: ...
```

### 5. `src/voice_mail/infrastructure/storage/local_audio_storage.py` — 새 파일

```py
import asyncio
from pathlib import Path


class LocalAudioStorage:
    """AudioStorage 포트의 구현. 업로드 폴더에 <thread_id>.wav로 저장한다."""

    def __init__(self, upload_dir: str):
        self._dir = Path(upload_dir)

    async def save(self, thread_id: str, data: bytes) -> str:
        path = self._dir / f"{thread_id}.wav"
        # 파일 쓰기는 동기 I/O라 스레드로 넘긴다.
        await asyncio.to_thread(self._dir.mkdir, parents=True, exist_ok=True)
        await asyncio.to_thread(path.write_bytes, data)
        return str(path)
```

### 6. `src/voice_mail/infrastructure/llm/audio_transcriber.py` — 전체 교체

모델 호출을 `try/except`로 감쌌다.

```py
import asyncio
import base64
from pathlib import Path
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage
from voice_mail.domain.errors import ModelUnavailable
from voice_mail.infrastructure.llm.prompts import TRANSCRIBE_PROMPT


class LlmAudioTranscriber:
    """AudioTranscriber 포트의 구현. 어떤 채팅 모델을 쓸지는 밖에서 주입받는다."""

    def __init__(self, llm: BaseChatModel):
        self._llm = llm

    async def transcribe(self, audio_path: str) -> str:
        # 파일 읽기는 이벤트 루프를 멈추는 동기 I/O라 스레드로 넘긴다.
        raw = await asyncio.to_thread(Path(audio_path).read_bytes)
        audio = base64.b64encode(raw).decode()
        # LangChain 표준 오디오 블록. 공급자 패키지가 각자의 형식(Gemini inline_data 등)으로 바꿔 보낸다.
        message = HumanMessage(content=[
            {"type": "text", "text": TRANSCRIBE_PROMPT},
            {"type": "audio", "base64": audio, "mime_type": "audio/wav"},
        ])
        try:
            response = await self._llm.ainvoke([message])
        except Exception as exc:  # 공급자마다 예외 종류가 달라 포트의 약속(ModelUnavailable)으로 바꾼다
            raise ModelUnavailable(f"전사 모델 호출 실패: {exc}") from exc
        return response.text.strip()
```

### 7. `src/voice_mail/infrastructure/llm/mail_writer.py` — 전체 교체

세 군데 모델 호출을 `_ask` 함수 하나로 감쌌다.

```py
from langchain_core.language_models import BaseChatModel
from voice_mail.domain.errors import ModelUnavailable
from voice_mail.domain.mail import DraftReview, EmailDraft, MailFacts
from voice_mail.infrastructure.llm.prompts import CRITIQUE_SYSTEM, EXTRACT_SYSTEM, REFINE_SYSTEM
from voice_mail.infrastructure.llm.schemas import ExtractedMail, ReviewResult, RevisedDraft


def _facts_xml(facts: MailFacts) -> str:
    return (
        "<facts>\n"
        f"받는 사람: {facts.recipient_name or '없음'}\n"
        f"목적: {facts.purpose}\n"
        f"마감: {facts.deadline or '없음'}\n"
        "</facts>"
    )


def _draft_xml(draft: EmailDraft) -> str:
    return f"<draft>\n제목: {draft.subject}\n본문:\n{draft.body}\n</draft>"


async def _ask(runnable, messages):
    try:
        return await runnable.ainvoke(messages)
    except Exception as exc:  # 네트워크 오류, 한도 초과, 구조화 출력 검증 실패를 한 가지로 묶는다
        raise ModelUnavailable(f"텍스트 모델 호출 실패: {exc}") from exc


class LlmMailWriter:
    """MailWriter 포트의 구현. Pydantic 응답을 도메인 값 객체로 바꿔서 돌려준다."""

    def __init__(self, llm: BaseChatModel):
        self._extractor = llm.with_structured_output(ExtractedMail)
        self._critic = llm.with_structured_output(ReviewResult)
        self._reviser = llm.with_structured_output(RevisedDraft)

    async def extract(self, transcript: str) -> tuple[MailFacts, EmailDraft]:
        result: ExtractedMail = await _ask(self._extractor, [
            ("system", EXTRACT_SYSTEM),
            ("human", f"<memo>\n{transcript}\n</memo>"),
        ])
        facts = MailFacts(result.recipient_name, result.recipient_email, result.purpose, result.deadline)
        return facts, EmailDraft(result.subject, result.body)

    async def critique(self, facts: MailFacts, draft: EmailDraft) -> DraftReview:
        result: ReviewResult = await _ask(self._critic, [
            ("system", CRITIQUE_SYSTEM),
            ("human", f"{_facts_xml(facts)}\n{_draft_xml(draft)}"),
        ])
        return DraftReview(result.score, result.feedback)

    async def refine(self, facts: MailFacts, draft: EmailDraft, review: DraftReview) -> EmailDraft:
        result: RevisedDraft = await _ask(self._reviser, [
            ("system", REFINE_SYSTEM),
            ("human", f"{_facts_xml(facts)}\n{_draft_xml(draft)}\n<feedback>\n{review.feedback}\n</feedback>"),
        ])
        return EmailDraft(result.subject, result.body)
```

### 8. `src/voice_mail/infrastructure/langgraph/engine.py` — 새 파일

`snapshot.created_at`은 저장된 체크포인트가 없으면 `None`이다. 이걸로 "이미 쓴 `thread_id`인가"를 판단한다.

```py
from collections.abc import Callable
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
    """

    def __init__(self, builder: StateGraph, checkpointer_factory: Callable[[], BaseCheckpointSaver]):
        self._builder = builder
        self._checkpointer_factory = checkpointer_factory
        self._app = None

    def _graph(self):
        if self._app is None:
            self._app = self._builder.compile(checkpointer=self._checkpointer_factory())
        return self._app

    @staticmethod
    def _config(thread_id: str) -> dict:
        return {"configurable": {"thread_id": thread_id}}

    async def exists(self, thread_id: str) -> bool:
        snapshot = await self._graph().aget_state(self._config(thread_id))
        return snapshot.created_at is not None  # 저장된 체크포인트가 없으면 None

    async def run(self, thread_id: str, audio_path: str) -> MailResult:
        start = {"thread_id": thread_id, "audio_path": audio_path, "iteration_count": 0}
        values = await self._graph().ainvoke(start, self._config(thread_id))
        return to_result(thread_id, values)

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

### 9. `src/voice_mail/application/service.py` — 새 파일

```py
from voice_mail.domain.audio import check_thread_id, check_wav
from voice_mail.domain.errors import DuplicateThread, ThreadNotFound
from voice_mail.domain.service.ports import AudioStorage
from voice_mail.domain.service.workflow_service import HistoryEntry, MailResult, VoiceMailWorkflow


class VoiceMailApplicationService:
    """유스케이스 순서만 안다: 검사 → 저장 → 그래프 실행. FastAPI도 LangGraph도 모른다."""

    def __init__(self, workflow: VoiceMailWorkflow, storage: AudioStorage):
        self._workflow = workflow
        self._storage = storage

    async def process(self, thread_id: str, audio: bytes) -> MailResult:
        check_thread_id(thread_id)
        check_wav(audio)
        if await self._workflow.exists(thread_id):
            raise DuplicateThread(f"이미 사용한 thread_id입니다: {thread_id}")
        path = await self._storage.save(thread_id, audio)
        return await self._workflow.run(thread_id, path)

    async def history(self, thread_id: str) -> list[HistoryEntry]:
        check_thread_id(thread_id)
        entries = await self._workflow.history(thread_id)
        if not entries:
            raise ThreadNotFound(f"실행 이력이 없습니다: {thread_id}")
        return entries
```

### 10. `src/voice_mail/presentation/dependencies.py` — 새 파일

```py
from voice_mail.application.service import VoiceMailApplicationService


def provide_voice_mail_service() -> VoiceMailApplicationService:
    # 실제 객체는 wiring에서 dependency_overrides로 바꿔 끼운다(교안 실습1 패턴).
    raise NotImplementedError("VoiceMailApplicationService가 바인딩되지 않았습니다.")
```

### 11. `src/voice_mail/presentation/schemas.py` — 새 파일

```py
from pydantic import BaseModel


class MailResultResponse(BaseModel):
    thread_id: str
    status: str | None
    transcript: str | None
    recipient_name: str | None
    recipient_email: str | None
    contact_action: str | None
    subject: str | None
    body: str | None
    quality_score: int | None
    quality_passed: bool | None
    iteration_count: int


class HistoryEntryResponse(BaseModel):
    step: int
    next_nodes: list[str]
    status: str | None
    quality_score: int | None
    created_at: str | None
```

### 12. `src/voice_mail/presentation/error_handlers.py` — 새 파일

`HTTP_413_CONTENT_TOO_LARGE`는 설치된 starlette 1.10의 현재 이름이다. 예전 이름 `HTTP_413_REQUEST_ENTITY_TOO_LARGE`는 deprecated다(`starlette/status.py`).

```py
from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse
from common.schemas import APIResponse
from voice_mail.domain.errors import VoiceMailError
from voice_mail.domain.mail import DomainError

# 도메인 오류 코드 → HTTP 상태. 도메인은 HTTP를 모르므로 바꾸는 표는 presentation에 둔다.
HTTP_STATUS = {
    "INVALID_THREAD_ID": status.HTTP_400_BAD_REQUEST,
    "THREAD_NOT_FOUND": status.HTTP_404_NOT_FOUND,
    "DUPLICATE_THREAD": status.HTTP_409_CONFLICT,
    "AUDIO_TOO_LARGE": status.HTTP_413_CONTENT_TOO_LARGE,
    "UNSUPPORTED_AUDIO": status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
    "MODEL_UNAVAILABLE": status.HTTP_502_BAD_GATEWAY,
}


def _fail(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status_code, content=APIResponse.fail(code=code, message=message).model_dump(mode="json"))


def register_voice_mail_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(VoiceMailError)
    async def voice_mail_error_handler(request: Request, exc: VoiceMailError):
        return _fail(HTTP_STATUS.get(exc.code, status.HTTP_400_BAD_REQUEST), exc.code, str(exc))

    @app.exception_handler(DomainError)
    async def domain_error_handler(request: Request, exc: DomainError):
        # 모델이 형식에 안 맞는 이메일을 뽑는 등 값 객체 규칙에 걸린 경우
        return _fail(status.HTTP_422_UNPROCESSABLE_CONTENT, "INVALID_MAIL_CONTENT", str(exc))
```

### 13. `src/voice_mail/presentation/routers/v1/router.py` — 새 파일

multipart 업로드는 `Form()`과 `File()`로 받는다. 0단계에서 설치한 `python-multipart`가 필요하다([FastAPI 파일 업로드 문서](https://fastapi.tiangolo.com/tutorial/request-files/)).

```py
from dataclasses import asdict
from typing import Annotated
from fastapi import APIRouter, Depends, File, Form, UploadFile
from common.schemas import APIResponse
from voice_mail.application.service import VoiceMailApplicationService
from voice_mail.domain.audio import MAX_AUDIO_BYTES
from voice_mail.presentation.dependencies import provide_voice_mail_service
from voice_mail.presentation.schemas import HistoryEntryResponse, MailResultResponse

router = APIRouter(prefix="/v1/voice-mail", tags=["Voice Mail API"])
Service = Annotated[VoiceMailApplicationService, Depends(provide_voice_mail_service)]


@router.post("/process", response_model=APIResponse[MailResultResponse])
async def process_voice_mail(
    service: Service,
    thread_id: Annotated[str, Form()],
    audio: Annotated[UploadFile, File()],
):
    # 한도보다 1바이트만 더 읽는다. 그보다 길면 한도 초과로 판단할 수 있다.
    data = await audio.read(MAX_AUDIO_BYTES + 1)
    result = await service.process(thread_id, data)
    return APIResponse.ok(data=MailResultResponse(**asdict(result)))


@router.get("/{thread_id}/history", response_model=APIResponse[list[HistoryEntryResponse]])
async def get_history(thread_id: str, service: Service):
    entries = await service.history(thread_id)
    return APIResponse.ok(data=[HistoryEntryResponse(**asdict(e)) for e in entries])
```

### 14. `src/wiring/voice_mail.py` — 새 파일

```py
from fastapi import FastAPI
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from common.config import get_settings
from common.database import DatabaseManager
from common.llm import get_audio_llm, get_llm
from voice_mail.application.service import VoiceMailApplicationService
from voice_mail.infrastructure.langgraph.engine import LangGraphVoiceMailEngine
from voice_mail.infrastructure.langgraph.nodes import VoiceMailNodes
from voice_mail.infrastructure.langgraph.workflow import build_workflow_graph
from voice_mail.infrastructure.llm.audio_transcriber import LlmAudioTranscriber
from voice_mail.infrastructure.llm.mail_writer import LlmMailWriter
from voice_mail.infrastructure.memory.mail_sender import LoggingMailSender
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
    sender=LoggingMailSender(),
)
engine = LangGraphVoiceMailEngine(
    build_workflow_graph(nodes),
    checkpointer_factory=lambda: AsyncPostgresSaver(db_manager.pool),
)
service = VoiceMailApplicationService(engine, LocalAudioStorage(settings.upload_dir))


def wire_voice_mail_dependencies(app: FastAPI) -> None:
    app.dependency_overrides[provide_voice_mail_service] = lambda: service
```

### 15. `src/wiring/__init__.py` — 새 파일

```py
from fastapi import FastAPI
from wiring.voice_mail import contact_repository, db_manager, wire_voice_mail_dependencies


async def init_infrastructure() -> None:
    await db_manager.initialize()
    await contact_repository.setup()


async def shutdown_infrastructure() -> None:
    await db_manager.close()


def wire_dependencies(app: FastAPI) -> None:
    wire_voice_mail_dependencies(app)


__all__ = ["init_infrastructure", "shutdown_infrastructure", "wire_dependencies"]
```

### 16. `src/main.py` — 새 파일

`setup_logging()`을 모듈 맨 위에서 한 번 부른다. 0단계 `common/logger.py`는 import만으로는 로그 설정을 하지 않는다. `register_exception_handlers`가 요청 ID 미들웨어도 같이 붙인다.

```py
from contextlib import asynccontextmanager
from fastapi import FastAPI
from common.exception_handlers import register_exception_handlers
from common.config import get_settings
from common.logger import get_logger, setup_logging
from voice_mail.presentation.error_handlers import register_voice_mail_error_handlers
from voice_mail.presentation.routers.v1.router import router as voice_mail_router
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
```

### 17. `tests/test_stage5_api.py` — 새 파일

실제 모델과 DB 없이 API 전체를 시험한다. 같은 엔진에 `InMemorySaver`와 가짜 어댑터를 꽂고, `dependency_overrides`로 서비스를 바꿔 끼운다. 시험용 WAV는 표준 라이브러리 `wave`로 만든다.

```py
import io
import wave
import pytest
from fakes import FakeTranscriber, RecordingMailSender, ScriptedMailWriter
from fastapi import FastAPI
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver
from common.exception_handlers import register_exception_handlers
from voice_mail.application.service import VoiceMailApplicationService
from voice_mail.domain.errors import ModelUnavailable
from voice_mail.domain.mail import Contact, EmailAddress, MailFacts
from voice_mail.infrastructure.langgraph.engine import LangGraphVoiceMailEngine
from voice_mail.infrastructure.langgraph.nodes import VoiceMailNodes
from voice_mail.infrastructure.langgraph.workflow import build_workflow_graph
from voice_mail.infrastructure.memory.contact_repository import InMemoryContactRepository
from voice_mail.infrastructure.storage.local_audio_storage import LocalAudioStorage
from voice_mail.presentation.dependencies import provide_voice_mail_service
from voice_mail.presentation.error_handlers import register_voice_mail_error_handlers
from voice_mail.presentation.routers.v1.router import router

FACTS = MailFacts("김민수", None, "회의 안건 요청", "12월 7일 오후 3시")


def make_wav(seconds: float = 0.1) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x00" * int(16000 * seconds))
    return buf.getvalue()


class BrokenTranscriber:
    async def transcribe(self, audio_path: str) -> str:
        raise ModelUnavailable("모델 서버 응답 없음")


def make_client(tmp_path, transcriber=None) -> TestClient:
    contacts = InMemoryContactRepository([Contact("김민수", EmailAddress("minsu@example.com"))])
    nodes = VoiceMailNodes(transcriber or FakeTranscriber("전사문"), ScriptedMailWriter(FACTS, [4]), contacts, RecordingMailSender())
    engine = LangGraphVoiceMailEngine(build_workflow_graph(nodes), checkpointer_factory=InMemorySaver)
    service = VoiceMailApplicationService(engine, LocalAudioStorage(str(tmp_path)))

    app = FastAPI()
    register_exception_handlers(app)
    register_voice_mail_error_handlers(app)
    app.dependency_overrides[provide_voice_mail_service] = lambda: service
    app.include_router(router)
    return TestClient(app)


def post(client, thread_id: str, data: bytes):
    return client.post("/v1/voice-mail/process", data={"thread_id": thread_id}, files={"audio": ("memo.wav", data, "audio/wav")})


def test_process_then_history(tmp_path):
    client = make_client(tmp_path)

    res = post(client, "t-api-1", make_wav())
    assert res.status_code == 200
    body = res.json()
    assert body["success"] is True
    assert body["data"]["status"] == "SENT"
    assert body["data"]["recipient_email"] == "minsu@example.com"
    assert (tmp_path / "t-api-1.wav").exists()

    hist = client.get("/v1/voice-mail/t-api-1/history")
    assert hist.status_code == 200
    assert hist.json()["data"][0]["status"] == "SENT"   # 최신 것이 먼저


@pytest.mark.parametrize(
    ("thread_id", "data", "status", "code"),
    [
        ("bad/../id", make_wav(), 400, "INVALID_THREAD_ID"),
        ("t-big", b"RIFF\x00\x00\x00\x00WAVE" + b"\x00" * (5 * 1024 * 1024), 413, "AUDIO_TOO_LARGE"),
        ("t-mp3", b"ID3\x04\x00\x00\x00\x00\x00\x00\x00\x00", 415, "UNSUPPORTED_AUDIO"),
    ],
)
def test_upload_is_rejected(tmp_path, thread_id, data, status, code):
    res = post(make_client(tmp_path), thread_id, data)
    assert res.status_code == status
    assert res.json()["code"] == code


def test_duplicate_thread_and_missing_history(tmp_path):
    client = make_client(tmp_path)
    assert post(client, "t-dup", make_wav()).status_code == 200

    dup = post(client, "t-dup", make_wav())
    assert (dup.status_code, dup.json()["code"]) == (409, "DUPLICATE_THREAD")

    missing = client.get("/v1/voice-mail/never-ran/history")
    assert (missing.status_code, missing.json()["code"]) == (404, "THREAD_NOT_FOUND")


def test_model_failure_is_502(tmp_path):
    res = post(make_client(tmp_path, transcriber=BrokenTranscriber()), "t-502", make_wav())
    assert (res.status_code, res.json()["code"]) == (502, "MODEL_UNAVAILABLE")


def test_missing_field_is_422(tmp_path):
    res = make_client(tmp_path).post("/v1/voice-mail/process", data={"thread_id": "t-x"})
    assert (res.status_code, res.json()["code"]) == (422, "REQUEST_VALIDATION_ERROR")
```

## 확인하기

**1. 테스트**

```powershell
uv run pytest
```

```text
17 passed
```

**2. 서버 띄우기.** 터미널 하나를 이 명령에 쓴다.

```powershell
uv run uvicorn main:app --app-dir src --loop asyncio:SelectorEventLoop --port 8000
```

`애플리케이션 시작: DB 풀과 테이블 준비`와 `Uvicorn running on http://127.0.0.1:8000`이 보이면 된다. 브라우저에서 `http://127.0.0.1:8000/docs`를 열면 API 문서가 나온다.

**3. curl로 확인.** 다른 터미널에서 실행한다. PowerShell에서는 `curl`이 다른 명령의 별칭일 수 있으니 `curl.exe`로 쓴다.

```powershell
curl.exe -X POST http://127.0.0.1:8000/v1/voice-mail/process -F "thread_id=api-demo-1" -F "audio=@data/samples/memo2_no_email.wav"
```

200과 함께 `"status":"NEEDS_CONTACT"`, `"recipient_name":"박서연"`이 나온다. 이어서 아래를 하나씩 실행해 상태 코드를 본다.

| 확인 | 명령 | 기대 |
| --- | --- | --- |
| 같은 `thread_id` 다시 | 위 명령을 한 번 더 | 409 `DUPLICATE_THREAD` |
| 이력 | `curl.exe http://127.0.0.1:8000/v1/voice-mail/api-demo-1/history` | 200, 최신 것부터 |
| 없는 이력 | `curl.exe http://127.0.0.1:8000/v1/voice-mail/nope-123/history` | 404 `THREAD_NOT_FOUND` |
| WAV 아님 | `-F "audio=@pyproject.toml"`로 바꿔 보내기 | 415 `UNSUPPORTED_AUDIO` |
| 이상한 `thread_id` | `-F "thread_id=bad id"` | 400 `INVALID_THREAD_ID` |

413은 5 MiB가 넘는 WAV가 필요하다. 테스트(`test_upload_is_rejected`)가 이미 확인하므로 curl로는 건너뛰어도 된다. 검증 때는 6가지 코드(200, 409, 404, 413, 415, 400)를 모두 실제 서버로 확인했다. 502는 Gemini가 503을 낼 때 실제로 나왔다.

## 자주 막히는 곳

| 증상 | 원인 | 해결 |
| --- | --- | --- |
| 서버 시작 때 `Psycopg cannot use the 'ProactorEventLoop'` | `--loop` 옵션이 빠졌다. | `--loop asyncio:SelectorEventLoop`을 붙인다. |
| `NotImplementedError: VoiceMailApplicationService가 바인딩되지 않았습니다` | `wire_dependencies(app)`를 안 불렀거나 테스트에서 override를 안 했다. | `main.py`와 테스트의 `dependency_overrides`를 확인한다. |
| `Form data requires "python-multipart"` | 패키지가 없다. | `uv add python-multipart` |
| 502 `MODEL_UNAVAILABLE` | 모델 서버 장애, 키 오류, 쿼터 초과 | 서버 로그에서 원래 예외를 본다. Gemini 503은 잠시 뒤 새 `thread_id`로 다시 보낸다. |
| 모든 요청이 409 | 실패한 요청과 같은 `thread_id`를 다시 썼다. | 새 `thread_id`를 쓴다(개념 노트 참고). |
| `ModuleNotFoundError: No module named 'wiring'` | `--app-dir src`가 빠졌다. | 서버 명령을 그대로 쓴다. |
