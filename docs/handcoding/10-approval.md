# 10단계. 챌린지: 승인 링크로 발송 전 사람 승인

> **완료 기준:** `uv run pytest`가 누적 36개 통과한다. 음성 메일을 처리하면 발송하지 않고 `PENDING_APPROVAL`에서 멈추며, 결과 화면과 API 응답에 `approval_url`이 나온다. 링크를 열면 초안 화면이 뜨고 승인·수정·반려 버튼으로 같은 `thread_id`를 재개한다. **서버를 껐다 켠 뒤에 눌러도** 재개된다. 같은 링크를 다시 쓰면 409, 토큰이 틀리면 403이다.

## 이 단계의 문제

- 지금은 4점이 나오면 바로 발송된다. 3단계에서 본 것처럼 말로 불러 준 이메일은 잘못 전사될 수 있고(`minsu` → `minsoo`), 9단계 규칙도 그건 못 잡는다. **보내기 전에 사람이 한 번 본다.**
- 승인은 몇 분, 몇 시간 뒤에 올 수 있다. 그동안 요청을 붙잡고 있을 수 없으니 그래프를 **멈추고 저장했다가** 나중에 이어서 돌려야 한다. 4단계 PostgreSQL 체크포인터가 이 일을 한다.
- 튜터님 권장 방식은 **승인 링크**다. 처리 결과에 링크가 나오고, 승인자가 그 링크를 열어 결정한다. 링크만 알면 누구나 승인하면 안 되므로 토큰을 붙인다.

```mermaid
sequenceDiagram
    participant U as 요청자
    participant API as 앱
    participant G as 그래프 (PostgreSQL)
    participant A as 승인자
    U->>API: POST /v1/voice-mail/process
    API->>G: run … critique_draft → prepare_approval(토큰 생성) → await_approval: interrupt()
    G-->>API: 멈춤 (status=PENDING_APPROVAL)
    API-->>U: approval_url = /voice-mail/{id}/approve?token=…
    Note over G: 서버를 재시작해도 체크포인트는 DB에 남아 있다
    A->>API: GET 승인 링크 (화면만 보여 줌)
    A->>API: POST 승인/수정/반려 (+토큰)
    API->>API: 대기 중인가? 토큰이 맞나? (409 / 403)
    API->>G: Command(resume=결정)
    G-->>API: await_approval 다시 실행 → send_email 또는 종료
    API-->>A: 303 → 결과 화면 (SENT / REJECTED)
```

## 개념 노트

### `interrupt()`와 `Command(resume=...)`

교안: Ch5 [3장 3강 Human-in-the-loop](https://app.notion.com/p/893d7350d19282f09914818f1ca3a288), [3장 4강 상태 수정](https://app.notion.com/p/1e9d7350d192832483d001d96ec03a39)

- 교안 3장 3강은 `compile(interrupt_before=["send_email"])`로 멈추고 `invoke(None, config)`로 재개한다. 수정은 3장 4강의 `update_state`로 한다.
- 이 프로젝트는 노드 안에서 `interrupt(값)`을 부르는 방식을 쓴다. 공식 문서는 정적 브레이크포인트(`interrupt_before`)를 디버깅용으로 소개하고, 사람 승인에는 `interrupt()`를 쓴다([Interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts)). 승인·수정·반려가 **하나의 재개 값**으로 들어오므로 `update_state`를 따로 부르지 않아도 된다.
- 동작 순서:
  1. 노드가 `interrupt({...})`를 부르면 그래프가 멈추고 체크포인트가 저장된다. `ainvoke`는 그때까지의 상태를 돌려준다.
  2. 같은 `thread_id`로 `ainvoke(Command(resume=값), config)`를 부르면, **멈췄던 노드가 처음부터 다시 실행되고** 이번에는 `interrupt()`가 `값`을 돌려준다.
- 그래서 지켜야 할 규칙이 있다. `interrupt()`가 있는 노드에서 그 앞에 부작용(발송, 토큰 생성)을 두면 재개할 때 한 번 더 일어난다. 그래서 노드를 둘로 나눴다.
  - `prepare_approval`: 토큰 만들기, `PENDING_APPROVAL` 표시. `interrupt` 없음.
  - `await_approval`: `interrupt()`만 부르고, 돌아온 결정을 상태 변경으로 바꾼다.
- 멈춘 그래프의 `aget_state(...).next`에는 멈춘 노드 이름(`('await_approval',)`)이 들어 있다. 엔진은 이것으로 "승인 대기 중인가"를 판단한다.

### 그래프에 승인을 끼울지 말지는 조립할 때 정한다

- `build_workflow_graph(nodes, require_approval=False)`가 기본값이다. 1~9단계 테스트는 그대로 승인 없이 돈다.
- `True`면 `critique_draft`의 "발송" 갈래가 `send_email` 대신 `prepare_approval`로 이어진다. `route_after_critique` 함수는 그대로 `"send_email"`을 돌려주고, 연결표(`path_map`)만 바뀐다.
- 앱에서는 wiring이 `require_approval=True`로 조립한다.

### 승인 링크 규칙 (PLAN.md "승인 링크 규칙")

| 규칙 | 코드 |
| --- | --- |
| 링크에 추측할 수 없는 토큰을 넣는다 | `secrets.token_urlsafe(32)` (`prepare_approval`) |
| 토큰은 시간 차이가 없는 비교로 확인한다 | `secrets.compare_digest` (응용 서비스 `approval`). 바이트로 바꿔 비교해 비ASCII 입력에도 예외가 나지 않는다 |
| GET은 보여 주기만, 결정은 POST로만 | 메신저 링크 미리보기가 GET을 열어도 발송되지 않는다 |
| 재개 전에 대기 중인지 확인 | `pending_approval`이 `None`이면 409 `NOT_PENDING_APPROVAL` |
| 쓴 토큰은 지운다 | `await_approval`이 `approval_token=""`로 바꾼다. 같은 링크를 다시 쓰면 409 |
| 토큰은 링크로만 나간다 | `MailResultResponse`에 토큰 칸이 없고 `approval_url`만 있다 |

### 수정 내용도 도메인 규칙을 지난다

- `ApprovalDecision`은 수정(`edit`)일 때 제목·본문이 비어 있으면 만들어지지 않는다(1단계의 `EmailDraft` 규칙 재사용). 주소를 고쳤으면 `EmailAddress`로 형식을 확인하고 소문자로 맞춘다.
- 규칙에 걸리면 `DomainError` → API는 422 `INVALID_MAIL_CONTENT`, 화면은 같은 승인 화면에 오류를 띄운다. 이때 그래프는 재개하지 않았으므로 계속 대기 중이다.

### 이 방식의 한계 (알고 쓰기)

- 결과 화면(`/voice-mail/{thread_id}`)에도 승인 링크가 보인다. 결과 화면 주소를 아는 사람은 승인도 할 수 있다. 실제 서비스라면 링크는 승인자에게만 보내고(메일, 메신저) 결과 화면에서는 숨긴다. 이 프로젝트는 PLAN에서 정한 대로 결과 화면과 API 응답으로 전한다.
- 같은 링크로 **동시에** 두 번 누르면 둘 다 확인을 통과할 수 있다. 코드에 `shortcut:` 주석으로 남겼다. 실서비스면 `thread_id` 단위 잠금을 건다.

## 코드

### 1. `src/voice_mail/domain/enums.py` — 전체 교체

`MailStatus`에 두 값, 새 `ApprovalAction`.

```py
from enum import StrEnum

class MailStatus(StrEnum):
    SENT = "SENT"                    # 모의 발송 완료
    NEEDS_CONTACT = "NEEDS_CONTACT"  # 수신자 이메일을 확정하지 못해 발송하지 않음
    PENDING_APPROVAL = "PENDING_APPROVAL"  # 발송 직전, 사람 승인을 기다리는 중
    REJECTED = "REJECTED"            # 승인자가 반려해 발송하지 않음

class ContactAction(StrEnum):
    MATCHED = "MATCHED"        # 주소록에 있던 연락처를 그대로 사용
    CREATED = "CREATED"        # 음성에 나온 이메일로 새로 등록
    UPDATED = "UPDATED"        # 음성에 나온 이메일로 기존 연락처 갱신
    UNRESOLVED = "UNRESOLVED"  # 이메일을 알 수 없음

class ApprovalAction(StrEnum):
    APPROVE = "approve"   # 초안 그대로 발송
    EDIT = "edit"         # 고친 제목·본문(·주소)으로 발송
    REJECT = "reject"     # 발송하지 않음
```

### 2. `src/voice_mail/domain/approval.py` — 새 파일

```py
from dataclasses import dataclass
from voice_mail.domain.enums import ApprovalAction
from voice_mail.domain.mail import EmailAddress, EmailDraft


@dataclass(frozen=True)
class ApprovalDecision:
    """승인자의 결정. 수정(EDIT)이면 고친 제목·본문이 비어 있지 않아야 만들어진다."""
    action: ApprovalAction
    subject: str | None = None
    body: str | None = None
    recipient_email: str | None = None   # 수정할 때만, 비우면 원래 주소 유지

    def __post_init__(self):
        if self.action != ApprovalAction.EDIT:
            return
        EmailDraft(self.subject or "", self.body or "")   # 비어 있으면 DomainError
        if self.recipient_email:
            object.__setattr__(self, "recipient_email", EmailAddress(self.recipient_email).value)
```

### 3. `src/voice_mail/domain/errors.py` — 전체 교체

맨 아래 두 오류가 추가됐다.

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


class MailSendFailed(VoiceMailError):
    """발송 실패. 발송 어댑터가 MCP 연결·도구 오류를 이것으로 바꿔 던진다."""
    code = "MAIL_SEND_FAILED"


class InvalidApprovalToken(VoiceMailError):
    code = "INVALID_APPROVAL_TOKEN"


class NotPendingApproval(VoiceMailError):
    code = "NOT_PENDING_APPROVAL"
```

### 4. `src/voice_mail/domain/state.py` — 전체 교체

`approval_token` 한 칸.

```py
import operator
from typing import Annotated, TypedDict

class VoiceMailState(TypedDict):
    """체크포인터에 저장되는 상태. 다시 읽을 수 있도록 str·int·bool 같은 기본 타입만 둔다."""
    thread_id: str
    audio_path: str                 # 서버가 저장한 WAV 경로 (오디오 바이트는 상태에 넣지 않는다)
    transcript: str
    recipient_name: str | None
    recipient_email: str | None
    purpose: str
    deadline: str | None
    subject: str
    body: str
    contact_action: str
    quality_score: int
    feedback: str
    iteration_count: int
    # 리듀서: 노드가 돌려준 리스트를 덮어쓰지 않고 기존 리스트 뒤에 이어 붙인다.
    review_history: Annotated[list[dict], operator.add]
    quality_passed: bool
    send_result: str
    status: str
    approval_token: str             # 승인 링크용 일회성 토큰 (10단계). 쓰고 나면 빈 문자열
```

### 5. `src/voice_mail/domain/service/workflow_service.py` — 전체 교체

`MailResult.approval_token`, 포트의 `pending_approval`, `resume_approval`.

```py
from dataclasses import dataclass
from typing import Protocol, runtime_checkable
from voice_mail.domain.approval import ApprovalDecision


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
    approval_token: str | None = None   # 승인 대기 중일 때만 값이 있다. 응답에는 링크로만 나간다.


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

    async def latest(self, thread_id: str) -> MailResult | None: ...

    async def pending_approval(self, thread_id: str) -> MailResult | None:
        """승인 대기로 멈춰 있으면 그 시점 결과, 아니면 None"""
        ...

    async def resume_approval(self, thread_id: str, decision: ApprovalDecision) -> MailResult: ...
```

### 6. `src/voice_mail/infrastructure/langgraph/nodes.py` — 전체 교체

맨 아래 두 노드가 추가됐다.

```py
import secrets
from langgraph.types import interrupt
from voice_mail.domain.enums import ApprovalAction, ContactAction, MailStatus
from voice_mail.domain.mail import DraftReview, EmailDraft, MailFacts, decide_contact
from voice_mail.domain.service.ports import AudioTranscriber, ContactRepository, MailSender, MailWriter
from voice_mail.domain.state import VoiceMailState

def _facts(state: VoiceMailState) -> MailFacts:
    return MailFacts(
        recipient_name=state["recipient_name"],
        recipient_email=state["recipient_email"],
        purpose=state["purpose"],
        deadline=state["deadline"],
    )

def _draft(state: VoiceMailState) -> EmailDraft:
    return EmailDraft(subject=state["subject"], body=state["body"])

class VoiceMailNodes:
    """그래프 노드 모음. 모델·주소록·발송기를 생성자로 받아 테스트에서는 가짜를 넣는다."""

    def __init__(
        self,
        transcriber: AudioTranscriber,
        writer: MailWriter,
        contacts: ContactRepository,
        sender: MailSender,
    ):
        self._transcriber = transcriber
        self._writer = writer
        self._contacts = contacts
        self._sender = sender

    async def process_audio(self, state: VoiceMailState) -> dict:
        transcript = await self._transcriber.transcribe(state["audio_path"])
        facts, draft = await self._writer.extract(transcript)
        # 노드는 바꾼 필드만 돌려주고, LangGraph가 기존 상태에 합친다.
        return {
            "transcript": transcript,
            "recipient_name": facts.recipient_name,
            "recipient_email": facts.recipient_email,
            "purpose": facts.purpose,
            "deadline": facts.deadline,
            "subject": draft.subject,
            "body": draft.body,
        }

    async def sync_contacts(self, state: VoiceMailState) -> dict:
        name = state["recipient_name"]
        matches = await self._contacts.find_by_name(name) if name else []
        decision = decide_contact(name, state["recipient_email"], matches)

        if decision.action == ContactAction.CREATED:
            await self._contacts.add(decision.contact)
        elif decision.action == ContactAction.UPDATED:
            await self._contacts.change_email(decision.contact.name, decision.contact.email)

        if decision.contact is None:
            return {"contact_action": decision.action.value, "status": MailStatus.NEEDS_CONTACT.value}
        return {"contact_action": decision.action.value, "recipient_email": decision.contact.email.value}

    async def critique_draft(self, state: VoiceMailState) -> dict:
        review = await self._writer.critique(_facts(state), _draft(state))
        return {
            "quality_score": review.score,
            "feedback": review.feedback,
            "review_history": [{"iteration": state["iteration_count"], "score": review.score, "feedback": review.feedback}],
        }

    async def refine_draft(self, state: VoiceMailState) -> dict:
        review = DraftReview(state["quality_score"], state["feedback"])
        revised = await self._writer.refine(_facts(state), _draft(state), review)
        return {
            "subject": revised.subject,
            "body": revised.body,
            "iteration_count": state["iteration_count"] + 1,
        }

    async def send_email(self, state: VoiceMailState) -> dict:
        result = await self._sender.send(
            thread_id=state["thread_id"],
            to=state["recipient_email"],
            subject=state["subject"],
            body=state["body"],
        )
        return {
            "quality_passed": DraftReview(state["quality_score"], state["feedback"]).passes,
            "send_result": result,
            "status": MailStatus.SENT.value,
        }

    async def prepare_approval(self, state: VoiceMailState) -> dict:
        # 토큰은 interrupt가 없는 이 노드에서 한 번만 만든다.
        # interrupt가 있는 노드는 재개될 때 처음부터 다시 실행되므로, 거기서 만들면 토큰이 바뀐다.
        return {"approval_token": secrets.token_urlsafe(32), "status": MailStatus.PENDING_APPROVAL.value}

    async def await_approval(self, state: VoiceMailState) -> dict:
        # 여기서 그래프가 멈추고 체크포인트가 저장된다. Command(resume=값)으로 재개하면 그 값이 반환된다.
        decision = interrupt({"thread_id": state["thread_id"], "to": state["recipient_email"], "subject": state["subject"]})
        update = {"approval_token": ""}   # 쓴 토큰은 지워서 같은 링크로 두 번 결정하지 못하게 한다
        if decision["action"] == ApprovalAction.REJECT:
            return {**update, "status": MailStatus.REJECTED.value}
        if decision["action"] == ApprovalAction.EDIT:
            update |= {"subject": decision["subject"], "body": decision["body"]}
            if decision.get("recipient_email"):
                update["recipient_email"] = decision["recipient_email"]
        return update
```

### 7. `src/voice_mail/infrastructure/langgraph/workflow.py` — 전체 교체

```py
from langgraph.graph import END, START, StateGraph
from voice_mail.domain.enums import MailStatus
from voice_mail.domain.mail import MAX_REFINEMENTS, PASSING_SCORE
from voice_mail.domain.state import VoiceMailState
from voice_mail.infrastructure.langgraph.nodes import VoiceMailNodes

def route_after_contacts(state: VoiceMailState) -> str:
    if state.get("status") == MailStatus.NEEDS_CONTACT:
        return "end"
    return "critique_draft"

def route_after_critique(state: VoiceMailState) -> str:
    # 과제 명세 Step 3: 4점 이상이거나 보완을 2회 했으면 발송한다.
    if state["quality_score"] >= PASSING_SCORE or state["iteration_count"] >= MAX_REFINEMENTS:
        return "send_email"
    return "refine_draft"

def route_after_approval(state: VoiceMailState) -> str:
    if state["status"] == MailStatus.REJECTED:
        return "end"
    return "send_email"

def build_workflow_graph(nodes: VoiceMailNodes, require_approval: bool = False) -> StateGraph:
    """require_approval=True면 발송 직전에 사람 승인(prepare_approval → await_approval)을 끼운다."""
    builder = StateGraph(VoiceMailState)

    builder.add_node("process_audio", nodes.process_audio)
    builder.add_node("sync_contacts", nodes.sync_contacts)
    builder.add_node("critique_draft", nodes.critique_draft)
    builder.add_node("refine_draft", nodes.refine_draft)
    builder.add_node("send_email", nodes.send_email)

    builder.add_edge(START, "process_audio")
    builder.add_edge("process_audio", "sync_contacts")
    builder.add_conditional_edges(
        "sync_contacts",
        route_after_contacts,
        {"critique_draft": "critique_draft", "end": END},
    )
    builder.add_conditional_edges(
        "critique_draft",
        route_after_critique,
        # route_after_critique가 "send_email"이라고 답하면, 승인을 쓸 때는 승인 노드로 먼저 간다.
        {"send_email": "prepare_approval" if require_approval else "send_email", "refine_draft": "refine_draft"},
    )
    builder.add_edge("refine_draft", "critique_draft")  # 순환: 보완 후 다시 검수
    builder.add_edge("send_email", END)

    if require_approval:
        builder.add_node("prepare_approval", nodes.prepare_approval)
        builder.add_node("await_approval", nodes.await_approval)
        builder.add_edge("prepare_approval", "await_approval")
        builder.add_conditional_edges(
            "await_approval",
            route_after_approval,
            {"send_email": "send_email", "end": END},
        )

    return builder
```

### 8. `src/voice_mail/infrastructure/langgraph/engine.py` — 전체 교체

`to_result`에 토큰, `pending_approval`, `resume_approval`이 추가됐다. 재개 실행에는 Langfuse 태그 `approval`이 붙어 8단계 세션에서 같은 `thread_id`로 이어 보인다.

```py
from collections.abc import Callable
from dataclasses import asdict
from langchain_core.callbacks import BaseCallbackHandler
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import StateGraph
from langgraph.types import Command
from voice_mail.domain.approval import ApprovalDecision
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
        approval_token=values.get("approval_token") or None,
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

    async def pending_approval(self, thread_id: str) -> MailResult | None:
        snapshot = await self._graph().aget_state(self._config(thread_id))
        # 멈춘 그래프의 snapshot.next에는 다음에 실행할(=멈춘) 노드 이름이 들어 있다.
        if "await_approval" not in snapshot.next:
            return None
        return to_result(thread_id, snapshot.values)

    async def resume_approval(self, thread_id: str, decision: ApprovalDecision) -> MailResult:
        # 재개 값은 체크포인트에 저장되므로 기본 타입 dict로 바꿔 넘긴다.
        resume = {**asdict(decision), "action": decision.action.value}
        values = await self._graph().ainvoke(Command(resume=resume), self._run_config(thread_id, ["voice-mail", "approval"]))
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

### 9. `src/voice_mail/application/service.py` — 전체 교체

`approval`, `decide`가 추가됐다.

```py
import secrets
from voice_mail.domain.approval import ApprovalDecision
from voice_mail.domain.audio import check_thread_id, check_wav
from voice_mail.domain.errors import DuplicateThread, InvalidApprovalToken, NotPendingApproval, ThreadNotFound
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

    async def result(self, thread_id: str) -> MailResult:
        check_thread_id(thread_id)
        latest = await self._workflow.latest(thread_id)
        if latest is None:
            raise ThreadNotFound(f"실행 이력이 없습니다: {thread_id}")
        return latest

    async def approval(self, thread_id: str, token: str) -> MailResult:
        """승인 링크 확인. 승인 대기 중이고 토큰이 맞을 때만 초안을 돌려준다."""
        check_thread_id(thread_id)
        pending = await self._workflow.pending_approval(thread_id)
        if pending is None:
            if not await self._workflow.exists(thread_id):
                raise ThreadNotFound(f"실행 이력이 없습니다: {thread_id}")
            raise NotPendingApproval(f"승인 대기 중인 메일이 아닙니다: {thread_id}")
        # 비교 시간이 같은 글자 수에 따라 달라지지 않게 compare_digest를 쓴다. 바이트로 바꿔 비ASCII 입력도 받는다.
        if not secrets.compare_digest(token.encode(), (pending.approval_token or "").encode()):
            raise InvalidApprovalToken("승인 링크가 올바르지 않습니다.")
        return pending

    async def decide(self, thread_id: str, token: str, decision: ApprovalDecision) -> MailResult:
        # shortcut: 같은 링크로 동시에 두 번 누르면 둘 다 확인을 통과할 수 있다, 실서비스면 thread_id 단위 잠금 추가
        await self.approval(thread_id, token)
        return await self._workflow.resume_approval(thread_id, decision)

    async def history(self, thread_id: str) -> list[HistoryEntry]:
        check_thread_id(thread_id)
        entries = await self._workflow.history(thread_id)
        if not entries:
            raise ThreadNotFound(f"실행 이력이 없습니다: {thread_id}")
        return entries
```

### 10. `src/voice_mail/presentation/error_handlers.py` — 전체 교체

403, 409 두 줄.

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
    "MAIL_SEND_FAILED": status.HTTP_502_BAD_GATEWAY,
    "INVALID_APPROVAL_TOKEN": status.HTTP_403_FORBIDDEN,
    "NOT_PENDING_APPROVAL": status.HTTP_409_CONFLICT,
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

### 11. `src/voice_mail/presentation/schemas.py` — 전체 교체

```py
from typing import Literal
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
    approval_url: str | None = None   # 승인 대기 중일 때만. 토큰은 이 링크 안에만 담긴다.


class ApprovalRequest(BaseModel):
    token: str
    decision: Literal["approve", "edit", "reject"]
    subject: str | None = None
    body: str | None = None
    recipient_email: str | None = None


class HistoryEntryResponse(BaseModel):
    step: int
    next_nodes: list[str]
    status: str | None
    quality_score: int | None
    created_at: str | None
```

### 12. `src/voice_mail/presentation/routers/v1/router.py` — 전체 교체

`approval_url`은 화면 라우터의 `approval_page` 이름으로 주소를 만든다.

```py
from dataclasses import asdict
from typing import Annotated
from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from common.schemas import APIResponse
from voice_mail.application.service import VoiceMailApplicationService
from voice_mail.domain.approval import ApprovalDecision
from voice_mail.domain.audio import MAX_AUDIO_BYTES
from voice_mail.domain.enums import ApprovalAction
from voice_mail.domain.service.workflow_service import MailResult
from voice_mail.presentation.dependencies import provide_voice_mail_service
from voice_mail.presentation.schemas import ApprovalRequest, HistoryEntryResponse, MailResultResponse

router = APIRouter(prefix="/v1/voice-mail", tags=["Voice Mail API"])
Service = Annotated[VoiceMailApplicationService, Depends(provide_voice_mail_service)]


def approval_url(request: Request, result: MailResult) -> str | None:
    """승인 대기 중이면 화면 라우터의 승인 페이지 주소를 만든다."""
    if not result.approval_token:
        return None
    url = request.url_for("approval_page", thread_id=result.thread_id)
    return str(url.include_query_params(token=result.approval_token))


def to_response(request: Request, result: MailResult) -> MailResultResponse:
    # MailResultResponse에 approval_token 칸이 없으므로 토큰 자체는 응답에 실리지 않는다.
    return MailResultResponse(**asdict(result), approval_url=approval_url(request, result))


@router.post("/process", response_model=APIResponse[MailResultResponse])
async def process_voice_mail(
    request: Request,
    service: Service,
    thread_id: Annotated[str, Form()],
    audio: Annotated[UploadFile, File()],
):
    # 한도보다 1바이트만 더 읽는다. 그보다 길면 한도 초과로 판단할 수 있다.
    data = await audio.read(MAX_AUDIO_BYTES + 1)
    result = await service.process(thread_id, data)
    return APIResponse.ok(data=to_response(request, result))


@router.post("/{thread_id}/approval", response_model=APIResponse[MailResultResponse])
async def decide_approval(request: Request, thread_id: str, body: ApprovalRequest, service: Service):
    decision = ApprovalDecision(ApprovalAction(body.decision), body.subject, body.body, body.recipient_email)
    result = await service.decide(thread_id, body.token, decision)
    return APIResponse.ok(data=to_response(request, result))


@router.get("/{thread_id}/history", response_model=APIResponse[list[HistoryEntryResponse]])
async def get_history(thread_id: str, service: Service):
    entries = await service.history(thread_id)
    return APIResponse.ok(data=[HistoryEntryResponse(**asdict(e)) for e in entries])
```

### 13. `src/voice_mail/presentation/routers/web.py` — 전체 교체

```py
from pathlib import Path
from typing import Annotated, Literal
from fastapi import APIRouter, Depends, File, Form, Request, UploadFile, status
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from voice_mail.application.service import VoiceMailApplicationService
from voice_mail.domain.approval import ApprovalDecision
from voice_mail.domain.audio import MAX_AUDIO_BYTES
from voice_mail.domain.enums import ApprovalAction
from voice_mail.domain.errors import VoiceMailError
from voice_mail.domain.mail import DomainError
from voice_mail.presentation.dependencies import provide_voice_mail_service
from voice_mail.presentation.error_handlers import HTTP_STATUS
from voice_mail.presentation.routers.v1.router import approval_url

# Jinja2Templates는 .html 파일을 자동 이스케이프한다. 전사문에 <script>가 있어도 글자로 보인다.
templates = Jinja2Templates(directory=Path(__file__).resolve().parent.parent / "templates")
router = APIRouter(tags=["Voice Mail Web"])
Service = Annotated[VoiceMailApplicationService, Depends(provide_voice_mail_service)]


def error_page(request: Request, exc: VoiceMailError, **context):
    return templates.TemplateResponse(
        request, "index.html", {"error": str(exc), **context},
        status_code=HTTP_STATUS.get(exc.code, status.HTTP_400_BAD_REQUEST),
    )


def result_redirect(request: Request, thread_id: str) -> RedirectResponse:
    # POST 뒤에는 결과 화면으로 보낸다(303). 새로고침해도 POST가 다시 일어나지 않는다.
    return RedirectResponse(request.url_for("result_page", thread_id=thread_id), status_code=status.HTTP_303_SEE_OTHER)


@router.get("/")
async def index(request: Request):
    return templates.TemplateResponse(request, "index.html")


@router.post("/voice-mail")
async def submit(
    request: Request,
    service: Service,
    thread_id: Annotated[str, Form()],
    audio: Annotated[UploadFile, File()],
):
    try:
        await service.process(thread_id, await audio.read(MAX_AUDIO_BYTES + 1))
    except VoiceMailError as exc:
        return error_page(request, exc, thread_id=thread_id)
    return result_redirect(request, thread_id)


@router.get("/voice-mail/{thread_id}", name="result_page")
async def result_page(request: Request, thread_id: str, service: Service):
    try:
        result = await service.result(thread_id)
        history = await service.history(thread_id)
    except VoiceMailError as exc:
        return error_page(request, exc)
    return templates.TemplateResponse(
        request, "result.html", {"r": result, "history": history, "approval_url": approval_url(request, result)},
    )


@router.get("/voice-mail/{thread_id}/approve", name="approval_page")
async def approval_page(request: Request, thread_id: str, token: str, service: Service):
    """승인 링크가 여는 화면. GET은 보여 주기만 한다(메신저 미리보기 등이 링크를 열어도 발송되지 않게)."""
    try:
        result = await service.approval(thread_id, token)
    except VoiceMailError as exc:
        return error_page(request, exc)
    return templates.TemplateResponse(request, "approve.html", {"r": result, "token": token})


@router.post("/voice-mail/{thread_id}/approve")
async def approval_submit(
    request: Request,
    thread_id: str,
    service: Service,
    token: Annotated[str, Form()],
    decision: Annotated[Literal["approve", "edit", "reject"], Form()],
    subject: Annotated[str, Form()] = "",
    body: Annotated[str, Form()] = "",
    recipient_email: Annotated[str, Form()] = "",
):
    try:
        choice = ApprovalDecision(ApprovalAction(decision), subject, body, recipient_email or None)
        await service.decide(thread_id, token, choice)
    except VoiceMailError as exc:
        return error_page(request, exc)
    except DomainError as exc:   # 수정 내용이 비었거나 주소 형식이 틀림 → 같은 화면에 오류와 함께 다시
        result = await service.approval(thread_id, token)
        return templates.TemplateResponse(
            request, "approve.html", {"r": result, "token": token, "error": str(exc)},
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )
    return result_redirect(request, thread_id)
```

### 14. `src/voice_mail/presentation/templates/approve.html` — 새 파일

버튼 세 개가 같은 폼을 보내고, 누른 버튼의 `name="decision"` 값이 함께 간다.

```html
{% extends "base.html" %}
{% block title %}{{ r.thread_id }} 승인{% endblock %}
{% block content %}
<h2>발송 전 승인</h2>
{% if error %}<p class="error">{{ error }}</p>{% endif %}
<div class="card">
  <p>thread_id: {{ r.thread_id }} · 검수 점수 {{ r.quality_score }} · 보완 {{ r.iteration_count }}회</p>
  <p>받는 사람: {{ r.recipient_name or "-" }} &lt;{{ r.recipient_email }}&gt; ({{ r.contact_action }})</p>
  <p><strong>{{ r.subject }}</strong></p>
  <pre>{{ r.body }}</pre>
</div>
<form method="post" action="/voice-mail/{{ r.thread_id }}/approve">
  <input type="hidden" name="token" value="{{ token }}">
  <label for="recipient_email">받는 주소 (고칠 때만)</label>
  <input type="text" id="recipient_email" name="recipient_email" value="{{ r.recipient_email }}">
  <label for="subject">제목</label>
  <input type="text" id="subject" name="subject" value="{{ r.subject }}">
  <label for="body">본문</label>
  <textarea id="body" name="body" rows="8">{{ r.body }}</textarea>
  <button type="submit" name="decision" value="approve">원래 초안으로 승인</button>
  <button type="submit" name="decision" value="edit">고친 내용으로 승인</button>
  <button type="submit" name="decision" value="reject">반려</button>
</form>
{% endblock %}
```

### 15. `src/voice_mail/presentation/templates/result.html` — 전체 교체

승인 대기 중이면 링크 칸이 보인다.

```html
{% extends "base.html" %}
{% block title %}{{ r.thread_id }} 결과{% endblock %}
{% block content %}
<div class="card">
  <p><span class="badge">{{ r.status or "처리 중 멈춤" }}</span> thread_id: {{ r.thread_id }}</p>
  <p>받는 사람: {{ r.recipient_name or "-" }} &lt;{{ r.recipient_email or "이메일 모름" }}&gt; ({{ r.contact_action or "-" }})</p>
  <p>검수 점수: {{ r.quality_score if r.quality_score is not none else "-" }} · 보완 {{ r.iteration_count }}회
     {% if r.quality_passed is false %}· 합격선 미달로 발송됨{% endif %}</p>
</div>
{% if approval_url %}
<p class="card">승인을 기다리는 중입니다. 승인자에게 이 링크를 전하세요: <a href="{{ approval_url }}">{{ approval_url }}</a></p>
{% endif %}
<h2>메일</h2>
<div class="card">
  <p><strong>{{ r.subject or "-" }}</strong></p>
  <pre>{{ r.body or "" }}</pre>
</div>
<h2>전사문</h2>
<pre>{{ r.transcript or "" }}</pre>
<h2>실행 이력 (최신순)</h2>
<table>
  <tr><th>step</th><th>다음 노드</th><th>상태</th><th>점수</th><th>시각</th></tr>
  {% for h in history %}
  <tr>
    <td>{{ h.step }}</td>
    <td>{{ h.next_nodes | join(", ") or "끝" }}</td>
    <td>{{ h.status or "" }}</td>
    <td>{{ h.quality_score if h.quality_score is not none else "" }}</td>
    <td>{{ h.created_at }}</td>
  </tr>
  {% endfor %}
</table>
{% endblock %}
```

### 16. `src/wiring/voice_mail.py` — 전체 교체

```py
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
```

### 17. `tests/test_stage10_approval.py` — 새 파일

마지막 테스트는 같은 저장소를 쓰는 **새 엔진**으로 재개해서 서버 재시작을 흉내 낸다.

```py
from urllib.parse import parse_qs, urlparse
import pytest
from fakes import FakeTranscriber, RecordingMailSender, ScriptedMailWriter
from fastapi import FastAPI
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver
from common.exception_handlers import register_exception_handlers
from test_stage5_api import FACTS, make_wav
from voice_mail.application.service import VoiceMailApplicationService
from voice_mail.domain.approval import ApprovalDecision
from voice_mail.domain.enums import ApprovalAction
from voice_mail.domain.mail import Contact, EmailAddress
from voice_mail.infrastructure.langgraph.engine import LangGraphVoiceMailEngine
from voice_mail.infrastructure.langgraph.nodes import VoiceMailNodes
from voice_mail.infrastructure.langgraph.workflow import build_workflow_graph
from voice_mail.infrastructure.memory.contact_repository import InMemoryContactRepository
from voice_mail.infrastructure.storage.local_audio_storage import LocalAudioStorage
from voice_mail.presentation.dependencies import provide_voice_mail_service
from voice_mail.presentation.error_handlers import register_voice_mail_error_handlers
from voice_mail.presentation.routers.v1.router import router as api_router
from voice_mail.presentation.routers.web import router as web_router


def make_engine(sender: RecordingMailSender, saver: InMemorySaver) -> LangGraphVoiceMailEngine:
    contacts = InMemoryContactRepository([Contact("김민수", EmailAddress("minsu@example.com"))])
    nodes = VoiceMailNodes(FakeTranscriber("전사문"), ScriptedMailWriter(FACTS, [4]), contacts, sender)
    return LangGraphVoiceMailEngine(build_workflow_graph(nodes, require_approval=True), checkpointer_factory=lambda: saver)


@pytest.fixture
def ctx(tmp_path):
    sender = RecordingMailSender()
    service = VoiceMailApplicationService(make_engine(sender, InMemorySaver()), LocalAudioStorage(str(tmp_path)))
    app = FastAPI()
    register_exception_handlers(app)
    register_voice_mail_error_handlers(app)
    app.dependency_overrides[provide_voice_mail_service] = lambda: service
    app.include_router(api_router)
    app.include_router(web_router)
    return TestClient(app), sender


def start(client, thread_id: str) -> tuple[dict, str]:
    res = client.post("/v1/voice-mail/process", data={"thread_id": thread_id}, files={"audio": ("m.wav", make_wav(), "audio/wav")})
    assert res.status_code == 200
    data = res.json()["data"]
    token = parse_qs(urlparse(data["approval_url"]).query)["token"][0]
    return data, token


def decide(client, thread_id: str, token: str, decision: str, **edits):
    return client.post(f"/v1/voice-mail/{thread_id}/approval", json={"token": token, "decision": decision, **edits})


def test_process_stops_before_sending(ctx):
    client, sender = ctx
    data, token = start(client, "ap-1")

    assert data["status"] == "PENDING_APPROVAL"
    assert "/voice-mail/ap-1/approve?token=" in data["approval_url"]
    assert "approval_token" not in data       # 토큰은 링크 안에만 있다
    assert sender.sent == []

    page = client.get(f"/voice-mail/ap-1/approve?token={token}")
    assert page.status_code == 200
    assert "회의 안건 요청" in page.text

    assert client.get("/voice-mail/ap-1/approve?token=wrong").status_code == 403


def test_approve_sends_once(ctx):
    client, sender = ctx
    _, token = start(client, "ap-2")

    bad = decide(client, "ap-2", "wrong", "approve")
    assert bad.status_code == 403
    assert bad.json()["code"] == "INVALID_APPROVAL_TOKEN"

    ok = decide(client, "ap-2", token, "approve")
    assert ok.status_code == 200
    assert ok.json()["data"]["status"] == "SENT"
    assert ok.json()["data"]["approval_url"] is None
    assert len(sender.sent) == 1

    again = decide(client, "ap-2", token, "approve")
    assert again.status_code == 409
    assert again.json()["code"] == "NOT_PENDING_APPROVAL"
    assert len(sender.sent) == 1

    statuses = [h["status"] for h in client.get("/v1/voice-mail/ap-2/history").json()["data"]]
    assert statuses[0] == "SENT" and "PENDING_APPROVAL" in statuses


def test_edit_sends_edited_mail(ctx):
    client, sender = ctx
    _, token = start(client, "ap-3")

    empty = decide(client, "ap-3", token, "edit", subject="제목", body="  ")
    assert empty.status_code == 422          # 빈 본문은 도메인 규칙 위반, 그래프는 그대로 대기

    res = decide(client, "ap-3", token, "edit", subject="고친 제목", body="고친 본문", recipient_email="MINSU.KIM@example.com")
    assert res.json()["data"]["status"] == "SENT"
    assert sender.sent[0]["to"] == "minsu.kim@example.com"
    assert sender.sent[0]["body"] == "고친 본문"


def test_reject_does_not_send(ctx):
    client, sender = ctx
    _, token = start(client, "ap-4")

    res = decide(client, "ap-4", token, "reject")
    assert res.json()["data"]["status"] == "REJECTED"
    assert sender.sent == []


def test_web_form_approves_and_redirects(ctx):
    client, sender = ctx
    _, token = start(client, "ap-5")

    res = client.post("/voice-mail/ap-5/approve", data={"token": token, "decision": "approve"}, follow_redirects=False)
    assert res.status_code == 303
    assert "SENT" in client.get("/voice-mail/ap-5").text
    assert len(sender.sent) == 1


async def test_new_engine_resumes_from_saved_checkpoint(tmp_path):
    # 서버 재시작 흉내: 같은 저장소(saver)를 쓰는 새 엔진·새 서비스로 재개한다.
    saver, sender = InMemorySaver(), RecordingMailSender()
    first = VoiceMailApplicationService(make_engine(sender, saver), LocalAudioStorage(str(tmp_path)))
    result = await first.process("ap-6", make_wav())

    second = VoiceMailApplicationService(make_engine(sender, saver), LocalAudioStorage(str(tmp_path)))
    done = await second.decide("ap-6", result.approval_token, ApprovalDecision(ApprovalAction.APPROVE))

    assert done.status == "SENT"
    assert len(sender.sent) == 1
```

## 확인하기

```powershell
uv run pytest
```

```text
36 passed
```

### 서버 재시작 후 재개

1. MCP 서버와 앱을 띄우고 화면(`/`)에서 WAV를 처리한다. 결과 화면 배지가 `PENDING_APPROVAL`이고 승인 링크가 보인다. `sent_mail.jsonl`에는 아직 아무것도 안 쌓였다.
2. 앱 서버를 끄고(Ctrl+C) 다시 띄운다.
3. 승인 링크를 연다. 초안, 받는 주소, 점수가 보인다.
4. "원래 초안으로 승인"을 누른다. 결과 화면으로 넘어가 배지가 `SENT`가 되고, 이력 표에 `PENDING_APPROVAL` 다음 `SENT`가 보인다. `sent_mail.jsonl`에 한 줄이 쌓인다.
5. 같은 링크를 다시 열면 "승인 대기 중인 메일이 아닙니다" (409).

검증 때는 별도 프로세스(스크립트)에서 실제 Luna와 PostgreSQL로 승인 대기 스레드를 만든 뒤 종료하고, 앱을 새로 띄워 브라우저에서 승인했다. 결과는 `SENT`, MCP 발송 기록 생성, 같은 링크 재사용 409였다.

## 자주 막히는 곳

| 증상 | 원인 | 해결 |
| --- | --- | --- |
| 승인했는데 토큰 오류(403) | `interrupt()`가 있는 노드에서 토큰을 만듦 → 재개 때 새 토큰으로 바뀜 | 토큰은 `prepare_approval`에서 |
| 승인 한 번에 메일이 두 번 | `interrupt()` 앞에 발송 코드가 있음 | 발송은 `send_email` 노드에만 |
| 멈추긴 하는데 재개가 안 됨 | 체크포인터 없이 compile. 설치된 1.2.25는 오류 없이 `__interrupt__`만 돌려주고 멈춘 지점을 저장하지 않는다 | `compile(checkpointer=...)` 필수 |
| 재시작 후 승인하면 404 | `InMemorySaver`로 띄움 | 앱 wiring은 `AsyncPostgresSaver` (4단계) |
| `NoMatchFound: approval_page` | API 라우터만 붙이고 화면 라우터를 안 붙임 | `main.py`에 `web_router` 포함 (6단계) |
| 수정 승인이 422 | 제목·본문이 비었거나 주소 형식 오류 | 화면에 뜬 오류대로 고쳐 다시 |
