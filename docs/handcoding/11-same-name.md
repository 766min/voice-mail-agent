# 11단계. 챌린지: 동명이인 되묻기

> **완료 기준:** `uv run pytest`가 누적 40개 통과한다. 주소록에 같은 이름이 두 명 있고 음성에 이메일이 없으면, 그래프가 `NEEDS_CHOICE`에서 멈추고 결과 화면에 후보 이메일 버튼이 나온다. 하나를 고르면 같은 `thread_id`로 재개해 검수를 거쳐 승인 대기(10단계)까지 간다.

## 이 단계의 문제

- 지금 `decide_contact`는 같은 이름이 2명 이상이면 `UNRESOLVED`로 보고 `NEEDS_CONTACT`로 끝낸다. 주소록에 있는 사람인데도 메일을 못 쓴다.
- 아무나 골라 보내면 엉뚱한 사람에게 간다. **사람에게 물어보고** 이어서 처리해야 한다.
- 10단계에서 만든 "멈추고 → 저장하고 → 재개" 방식을 한 번 더 쓴다. 이번에는 수신자를 확정하는 자리(`sync_contacts` 바로 뒤)에서 멈춘다.

```mermaid
flowchart TD
    C[sync_contacts] -->|이메일 확정| Q[critique_draft]
    C -->|0명| N[NEEDS_CONTACT 종료]
    C -->|2명 이상, 음성에 이메일 없음| H["choose_contact<br/>interrupt(후보 목록)"]
    H -->|"Command(resume={email})"| Q
    Q --> R[refine 루프]
    Q --> P[prepare_approval → await_approval]
    P --> S[send_email]
```

## 개념 노트

### 판단은 도메인, 멈춤은 그래프

교안: Ch5 [3장 3강 Human-in-the-loop](https://app.notion.com/p/893d7350d19282f09914818f1ca3a288), [2장 1강 조건부 엣지](https://app.notion.com/p/89bd7350d19282c4aa1d813da688ef55)

- "누구인지 모른다"는 판단은 여전히 순수 함수 `decide_contact`가 한다. 새 결과 `ContactAction.AMBIGUOUS`를 돌려줄 뿐이다.
- 음성에 이메일이 있으면 묻지 않는다. 후보 중 한 명의 주소와 같으면 `MATCHED`, 아니면 지금처럼 `CREATED`다.
- `sync_contacts` 노드가 `AMBIGUOUS`를 받으면 후보 이메일 목록을 상태(`contact_candidates`)에 넣고 `status=NEEDS_CHOICE`로 표시한다. 조건부 엣지 `route_after_contacts`가 이 값을 보고 `choose_contact`로 보낸다.

### `choose_contact`도 `interrupt()`만 부른다

- 10단계 규칙과 같다. 멈추는 노드는 재개될 때 처음부터 다시 돌므로, 그 노드에는 `interrupt()`와 "돌아온 값을 상태로 바꾸기"만 둔다.
- 재개 값은 `{"email": "고른 주소"}`다. 노드는 받는 주소를 그 값으로, `contact_action`을 `MATCHED`로 바꾸고 `status`를 비운다. 그다음은 원래 흐름(`critique_draft` → … → 승인)이다.

### 고른 값은 응용 서비스가 확인한다

- `choose_contact(thread_id, email)`의 순서: `thread_id` 형식 → 선택 대기 중인가(아니면 409 `NOT_PENDING_CHOICE`) → 이메일 형식(`EmailAddress`, 틀리면 422) → **후보 목록에 있는가**(없으면 400 `INVALID_CONTACT_CHOICE`) → 재개.
- 후보 확인을 빼면 API로 아무 주소나 넣어 보낼 수 있다. 후보 목록은 클라이언트가 보낸 값이 아니라 체크포인트에 저장된 값으로 비교한다.
- 승인과 달리 토큰은 없다. 여기서 고른 뒤에도 10단계 승인을 거쳐야 발송되기 때문이다(PLAN.md 결정).

### 엔진의 "어디서 멈췄나" 확인을 하나로

- `pending_approval`과 `pending_choice`는 노드 이름만 다르다. 엔진 안에 `_paused_at(thread_id, 노드이름)`을 두고 둘 다 이걸 쓴다.

## 코드

### 1. `src/voice_mail/domain/enums.py` — 전체 교체

`NEEDS_CHOICE`, `AMBIGUOUS`가 추가됐다.

```py
from enum import StrEnum

class MailStatus(StrEnum):
    SENT = "SENT"                    # 모의 발송 완료
    NEEDS_CONTACT = "NEEDS_CONTACT"  # 수신자 이메일을 확정하지 못해 발송하지 않음
    PENDING_APPROVAL = "PENDING_APPROVAL"  # 발송 직전, 사람 승인을 기다리는 중
    REJECTED = "REJECTED"            # 승인자가 반려해 발송하지 않음
    NEEDS_CHOICE = "NEEDS_CHOICE"    # 같은 이름이 여러 명이라 사람이 고르기를 기다리는 중

class ContactAction(StrEnum):
    MATCHED = "MATCHED"        # 주소록에 있던 연락처를 그대로 사용
    CREATED = "CREATED"        # 음성에 나온 이메일로 새로 등록
    UPDATED = "UPDATED"        # 음성에 나온 이메일로 기존 연락처 갱신
    UNRESOLVED = "UNRESOLVED"  # 이메일을 알 수 없음
    AMBIGUOUS = "AMBIGUOUS"    # 같은 이름이 여러 명이라 누구인지 모름 (11단계)

class ApprovalAction(StrEnum):
    APPROVE = "approve"   # 초안 그대로 발송
    EDIT = "edit"         # 고친 제목·본문(·주소)으로 발송
    REJECT = "reject"     # 발송하지 않음
```

### 2. `src/voice_mail/domain/mail.py` — 전체 교체

`decide_contact` 끝부분: 2명 이상이면 `AMBIGUOUS`.

```py
import re
from dataclasses import dataclass
from voice_mail.domain.enums import ContactAction

EMAIL_PATTERN = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
PASSING_SCORE = 4      # 이 점수 이상이면 검수 통과
MAX_REFINEMENTS = 2    # 보완은 최대 2회

class DomainError(ValueError):
    """도메인 규칙 위반"""

@dataclass(frozen=True)
class EmailAddress:
    """형식이 올바른 이메일만 만들어지는 값 객체"""
    value: str

    def __post_init__(self):
        normalized = self.value.strip().lower()
        if not EMAIL_PATTERN.match(normalized):
            raise DomainError(f"유효하지 않은 이메일 주소: {self.value}")
        # frozen dataclass라 일반 대입이 막혀 있어 object.__setattr__로 정규화 값을 넣는다.
        object.__setattr__(self, "value", normalized)

@dataclass(frozen=True)
class Contact:
    name: str
    email: EmailAddress

@dataclass(frozen=True)
class MailFacts:
    """음성 메모에서 뽑은 사실. 보완 루프가 바꾸면 안 되는 값들이다."""
    recipient_name: str | None
    recipient_email: str | None
    purpose: str
    deadline: str | None

@dataclass(frozen=True)
class EmailDraft:
    subject: str
    body: str

    def __post_init__(self):
        if not self.subject.strip() or not self.body.strip():
            raise DomainError("메일 제목과 본문은 비어 있을 수 없다")

@dataclass(frozen=True)
class DraftReview:
    score: int
    feedback: str

    def __post_init__(self):
        if not isinstance(self.score, int) or not 1 <= self.score <= 5:
            raise DomainError(f"검수 점수는 1~5 정수여야 한다: {self.score}")

    @property
    def passes(self) -> bool:
        return self.score >= PASSING_SCORE

@dataclass(frozen=True)
class ContactDecision:
    action: ContactAction
    contact: Contact | None

def decide_contact(name: str | None, spoken_email: str | None, matches: list[Contact]) -> ContactDecision:
    """주소록 검색 결과와 음성에 나온 이메일로 수신자를 정한다. (DB를 모르는 순수 함수)"""
    if not name:
        return ContactDecision(ContactAction.UNRESOLVED, None)

    if spoken_email:
        email = EmailAddress(spoken_email)
        if any(c.email == email for c in matches):
            return ContactDecision(ContactAction.MATCHED, Contact(name, email))
        if len(matches) == 1:
            return ContactDecision(ContactAction.UPDATED, Contact(name, email))
        return ContactDecision(ContactAction.CREATED, Contact(name, email))

    if len(matches) == 1:
        return ContactDecision(ContactAction.MATCHED, matches[0])
    if len(matches) >= 2:
        return ContactDecision(ContactAction.AMBIGUOUS, None)   # 누구인지는 사람이 고른다
    return ContactDecision(ContactAction.UNRESOLVED, None)
```

### 3. `src/voice_mail/domain/errors.py` — 전체 교체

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


class NotPendingChoice(VoiceMailError):
    code = "NOT_PENDING_CHOICE"


class InvalidContactChoice(VoiceMailError):
    code = "INVALID_CONTACT_CHOICE"
```

### 4. `src/voice_mail/domain/state.py` — 전체 교체

`contact_candidates` 칸. 선택 뒤 `status`를 `None`으로 비우므로 타입을 `str | None`으로 바꿨다.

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
    status: str | None
    approval_token: str             # 승인 링크용 일회성 토큰 (10단계). 쓰고 나면 빈 문자열
    contact_candidates: list[str]   # 동명이인 후보 이메일 (11단계). 리듀서 없이 덮어쓴다
```

### 5. `src/voice_mail/domain/service/workflow_service.py` — 전체 교체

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
    contact_candidates: tuple[str, ...] = ()   # 동명이인으로 멈췄을 때 고를 수 있는 이메일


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

    async def pending_choice(self, thread_id: str) -> MailResult | None:
        """동명이인 선택 대기로 멈춰 있으면 그 시점 결과, 아니면 None"""
        ...

    async def resume_choice(self, thread_id: str, email: str) -> MailResult: ...
```

### 6. `src/voice_mail/infrastructure/langgraph/nodes.py` — 전체 교체

`sync_contacts`에 `AMBIGUOUS` 갈래, 맨 아래 `choose_contact`.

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

        if decision.action == ContactAction.AMBIGUOUS:
            return {
                "contact_action": decision.action.value,
                "contact_candidates": [c.email.value for c in matches],
                "status": MailStatus.NEEDS_CHOICE.value,
            }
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

    async def choose_contact(self, state: VoiceMailState) -> dict:
        # interrupt만 부르는 노드. 재개 값 {"email": ...}은 응용 서비스가 후보 중 하나인지 확인한 뒤 넘긴다.
        choice = interrupt({"thread_id": state["thread_id"], "candidates": state["contact_candidates"]})
        return {
            "recipient_email": choice["email"],
            "contact_action": ContactAction.MATCHED.value,
            "status": None,   # 선택이 끝났으니 NEEDS_CHOICE를 지운다. 이후 노드가 다시 채운다
        }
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
    if state.get("status") == MailStatus.NEEDS_CHOICE:
        return "choose_contact"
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
    builder.add_node("choose_contact", nodes.choose_contact)

    builder.add_edge(START, "process_audio")
    builder.add_edge("process_audio", "sync_contacts")
    builder.add_conditional_edges(
        "sync_contacts",
        route_after_contacts,
        {"critique_draft": "critique_draft", "choose_contact": "choose_contact", "end": END},
    )
    builder.add_edge("choose_contact", "critique_draft")   # 고른 뒤에는 원래 흐름으로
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
        contact_candidates=tuple(values.get("contact_candidates") or ()),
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

    async def _paused_at(self, thread_id: str, node: str) -> MailResult | None:
        snapshot = await self._graph().aget_state(self._config(thread_id))
        # 멈춘 그래프의 snapshot.next에는 다음에 실행할(=멈춘) 노드 이름이 들어 있다.
        if node not in snapshot.next:
            return None
        return to_result(thread_id, snapshot.values)

    async def pending_approval(self, thread_id: str) -> MailResult | None:
        return await self._paused_at(thread_id, "await_approval")

    async def pending_choice(self, thread_id: str) -> MailResult | None:
        return await self._paused_at(thread_id, "choose_contact")

    async def resume_choice(self, thread_id: str, email: str) -> MailResult:
        config = self._run_config(thread_id, ["voice-mail", "contact-choice"])
        values = await self._graph().ainvoke(Command(resume={"email": email}), config)
        return to_result(thread_id, values)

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

```py
import secrets
from voice_mail.domain.approval import ApprovalDecision
from voice_mail.domain.audio import check_thread_id, check_wav
from voice_mail.domain.errors import (
    DuplicateThread,
    InvalidApprovalToken,
    InvalidContactChoice,
    NotPendingApproval,
    NotPendingChoice,
    ThreadNotFound,
)
from voice_mail.domain.mail import EmailAddress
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

    async def choose_contact(self, thread_id: str, email: str) -> MailResult:
        """동명이인 중 한 명을 고르고 재개한다. 발송 여부는 뒤의 승인 단계가 다시 막는다."""
        check_thread_id(thread_id)
        pending = await self._workflow.pending_choice(thread_id)
        if pending is None:
            if not await self._workflow.exists(thread_id):
                raise ThreadNotFound(f"실행 이력이 없습니다: {thread_id}")
            raise NotPendingChoice(f"수신자 선택을 기다리는 메일이 아닙니다: {thread_id}")
        chosen = EmailAddress(email).value   # 형식이 틀리면 DomainError(422)
        if chosen not in pending.contact_candidates:
            raise InvalidContactChoice(f"후보에 없는 주소입니다: {email}")
        return await self._workflow.resume_choice(thread_id, chosen)

    async def history(self, thread_id: str) -> list[HistoryEntry]:
        check_thread_id(thread_id)
        entries = await self._workflow.history(thread_id)
        if not entries:
            raise ThreadNotFound(f"실행 이력이 없습니다: {thread_id}")
        return entries
```

### 10. `src/voice_mail/presentation/error_handlers.py` — 전체 교체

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
    "NOT_PENDING_CHOICE": status.HTTP_409_CONFLICT,
    "INVALID_CONTACT_CHOICE": status.HTTP_400_BAD_REQUEST,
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
    contact_candidates: list[str] = []   # 동명이인으로 멈췄을 때 고를 이메일


class ApprovalRequest(BaseModel):
    token: str
    decision: Literal["approve", "edit", "reject"]
    subject: str | None = None
    body: str | None = None
    recipient_email: str | None = None


class ContactChoiceRequest(BaseModel):
    email: str


class HistoryEntryResponse(BaseModel):
    step: int
    next_nodes: list[str]
    status: str | None
    quality_score: int | None
    created_at: str | None
```

### 12. `src/voice_mail/presentation/routers/v1/router.py` — 전체 교체

`POST /{thread_id}/contact-choice`가 추가됐다.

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
from voice_mail.presentation.schemas import ApprovalRequest, ContactChoiceRequest, HistoryEntryResponse, MailResultResponse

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


@router.post("/{thread_id}/contact-choice", response_model=APIResponse[MailResultResponse])
async def choose_contact(request: Request, thread_id: str, body: ContactChoiceRequest, service: Service):
    result = await service.choose_contact(thread_id, body.email)
    return APIResponse.ok(data=to_response(request, result))


@router.get("/{thread_id}/history", response_model=APIResponse[list[HistoryEntryResponse]])
async def get_history(thread_id: str, service: Service):
    entries = await service.history(thread_id)
    return APIResponse.ok(data=[HistoryEntryResponse(**asdict(e)) for e in entries])
```

### 13. `src/voice_mail/presentation/routers/web.py` — 전체 교체

화면용 `POST /voice-mail/{thread_id}/contact-choice`가 추가됐다.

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


@router.post("/voice-mail/{thread_id}/contact-choice")
async def contact_choice_submit(request: Request, thread_id: str, service: Service, email: Annotated[str, Form()]):
    try:
        await service.choose_contact(thread_id, email)
    except VoiceMailError as exc:
        return error_page(request, exc)
    return result_redirect(request, thread_id)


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

### 14. `src/voice_mail/presentation/templates/result.html` — 전체 교체

`NEEDS_CHOICE`이면 후보마다 버튼이 하나씩 나온다. 누른 버튼의 `value`가 `email`로 전송된다.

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
{% if r.contact_candidates and r.status == "NEEDS_CHOICE" %}
<form method="post" action="/voice-mail/{{ r.thread_id }}/contact-choice">
  <p>주소록에 {{ r.recipient_name }} 님이 여러 명입니다. 받는 사람을 고르세요.</p>
  {% for email in r.contact_candidates %}
  <button type="submit" name="email" value="{{ email }}">{{ email }}</button>
  {% endfor %}
</form>
{% endif %}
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

### 15. `tests/test_stage11_same_name.py` — 새 파일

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
from voice_mail.domain.enums import ContactAction
from voice_mail.domain.mail import Contact, EmailAddress, decide_contact
from voice_mail.infrastructure.langgraph.engine import LangGraphVoiceMailEngine
from voice_mail.infrastructure.langgraph.nodes import VoiceMailNodes
from voice_mail.infrastructure.langgraph.workflow import build_workflow_graph
from voice_mail.infrastructure.memory.contact_repository import InMemoryContactRepository
from voice_mail.infrastructure.storage.local_audio_storage import LocalAudioStorage
from voice_mail.presentation.dependencies import provide_voice_mail_service
from voice_mail.presentation.error_handlers import register_voice_mail_error_handlers
from voice_mail.presentation.routers.v1.router import router as api_router
from voice_mail.presentation.routers.web import router as web_router

TWO_MINSU = [
    Contact("김민수", EmailAddress("minsu@example.com")),
    Contact("김민수", EmailAddress("minsu.kim@sales.example.com")),
]


def test_two_matches_without_spoken_email_is_ambiguous():
    assert decide_contact("김민수", None, TWO_MINSU).action == ContactAction.AMBIGUOUS
    # 음성에 이메일이 있고 그중 한 명과 같으면 묻지 않는다
    assert decide_contact("김민수", "minsu@example.com", TWO_MINSU).action == ContactAction.MATCHED


@pytest.fixture
def ctx(tmp_path):
    sender = RecordingMailSender()
    nodes = VoiceMailNodes(FakeTranscriber("전사문"), ScriptedMailWriter(FACTS, [4]), InMemoryContactRepository(TWO_MINSU), sender)
    engine = LangGraphVoiceMailEngine(build_workflow_graph(nodes, require_approval=True), checkpointer_factory=InMemorySaver)
    service = VoiceMailApplicationService(engine, LocalAudioStorage(str(tmp_path)))
    app = FastAPI()
    register_exception_handlers(app)
    register_voice_mail_error_handlers(app)
    app.dependency_overrides[provide_voice_mail_service] = lambda: service
    app.include_router(api_router)
    app.include_router(web_router)
    return TestClient(app), sender


def process(client, thread_id: str) -> dict:
    res = client.post("/v1/voice-mail/process", data={"thread_id": thread_id}, files={"audio": ("m.wav", make_wav(), "audio/wav")})
    return res.json()["data"]


def test_stops_and_lists_candidates(ctx):
    client, sender = ctx
    data = process(client, "same-1")

    assert data["status"] == "NEEDS_CHOICE"
    assert data["contact_action"] == "AMBIGUOUS"
    assert data["contact_candidates"] == ["minsu@example.com", "minsu.kim@sales.example.com"]
    assert data["approval_url"] is None
    assert sender.sent == []

    page = client.get("/voice-mail/same-1")
    assert "김민수 님이 여러 명입니다" in page.text
    assert 'value="minsu.kim@sales.example.com"' in page.text


def test_choice_resumes_into_approval_then_send(ctx):
    client, sender = ctx
    process(client, "same-2")

    bad = client.post("/v1/voice-mail/same-2/contact-choice", json={"email": "other@example.com"})
    assert bad.status_code == 400
    assert bad.json()["code"] == "INVALID_CONTACT_CHOICE"

    chosen = client.post("/v1/voice-mail/same-2/contact-choice", json={"email": "Minsu.Kim@Sales.example.com"}).json()["data"]
    assert chosen["status"] == "PENDING_APPROVAL"          # 고른 뒤 검수 → 승인 대기
    assert chosen["recipient_email"] == "minsu.kim@sales.example.com"
    assert chosen["contact_action"] == "MATCHED"
    assert sender.sent == []

    again = client.post("/v1/voice-mail/same-2/contact-choice", json={"email": "minsu@example.com"})
    assert again.status_code == 409

    token = parse_qs(urlparse(chosen["approval_url"]).query)["token"][0]
    sent = client.post("/v1/voice-mail/same-2/approval", json={"token": token, "decision": "approve"}).json()["data"]
    assert sent["status"] == "SENT"
    assert sender.sent[0]["to"] == "minsu.kim@sales.example.com"


def test_web_choice_redirects(ctx):
    client, _ = ctx
    process(client, "same-3")

    res = client.post("/voice-mail/same-3/contact-choice", data={"email": "minsu@example.com"}, follow_redirects=False)
    assert res.status_code == 303
    assert "PENDING_APPROVAL" in client.get("/voice-mail/same-3").text
```

## 확인하기

```powershell
uv run pytest
```

```text
40 passed
```

실제로 볼 때는 주소록에 같은 이름을 두 명 넣는다(검증 때 쓴 값).

```powershell
docker compose exec postgres psql -U postgres -d voice_mail -c "INSERT INTO contacts(name, email) VALUES ('이서준', 'seojun.lee@example.com'), ('이서준', 'sj.lee@partner.example.com') ON CONFLICT DO NOTHING"
```

그리고 이메일 없이 "이서준 님에게 …"라고 녹음한 WAV를 처리한다.

| 화면 | 보이는 것 |
| --- | --- |
| 처리 직후 결과 화면 | 배지 `NEEDS_CHOICE`, "이서준 <이메일 모름> (AMBIGUOUS)", "주소록에 이서준 님이 여러 명입니다" 아래 이메일 버튼 2개 |
| `sj.lee@partner.example.com` 클릭 | 배지 `PENDING_APPROVAL`, "이서준 <sj.lee@partner.example.com> (MATCHED)", 점수, 승인 링크 |
| 승인 링크에서 승인 | `SENT` (10단계와 같음) |

검증 때는 별도 프로세스로 선택 대기 스레드를 만든 뒤 새로 띄운 앱에서 버튼을 눌러 위 결과를 확인했다.

## 자주 막히는 곳

| 증상 | 원인 | 해결 |
| --- | --- | --- |
| 같은 이름 2명인데 `NEEDS_CONTACT`로 끝남 | `decide_contact`가 아직 `UNRESOLVED`를 돌려줌 | `len(matches) >= 2` 갈래 추가 |
| 선택 후에도 배지가 `NEEDS_CHOICE` | `choose_contact`가 `status`를 안 비움 | `"status": None` |
| `KeyError: 'contact_candidates'` | 2단계 시작 입력에 칸이 없는데 `state["..."]`로 읽음 | `sync_contacts`가 넣은 뒤에만 읽거나 `state.get` 사용 |
| `uv run pytest` 뒤에 넣어 둔 연락처가 사라짐 | 4단계 테스트가 앱 DB를 쓰고 있음 | 4단계의 테스트 전용 DB(`voice_mail_test`) 설정 확인 |
