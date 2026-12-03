# 1단계. 고정 데이터로 완주

> **완료 기준:** `uv run pytest`가 통과한다. 한 건의 실행에서 수신 주소, 기한, 점수 4, 보완 0회, 모의 발송 1건을 확인하고, 각 필드를 어떤 노드가 채웠는지 설명할 수 있다.

## 이 단계의 문제

그래프를 처음 만들 때 실제 모델과 DB까지 붙이면, 뭔가 안 될 때 원인이 모델인지 프롬프트인지 그래프인지 알 수 없다. 그래서 이번 단계는 **모델도 DB도 없이** 그래프가 처음부터 끝까지 도는 것만 확인한다. 모델 자리에는 정해진 값을 돌려주는 가짜를 꽂는다.

그래프는 일부러 분기 없는 직선으로 만든다. 점수가 낮을 때의 분기는 2단계에서 붙인다.

```mermaid
flowchart LR
    S([START]) --> A[process_audio] --> C[sync_contacts] --> Q[critique_draft] --> M[send_email] --> E([END])
```

## 개념 노트

### 상태(State)는 `TypedDict`, 노드는 "바꾼 필드만" 돌려준다

교안: Ch5 [1장 3강 상태 모델링](https://app.notion.com/p/a44d7350d19282018e6301182a4688ed), [1장 4강 노드와 엣지](https://app.notion.com/p/b71d7350d1928318b97c01878b27da41), [2장 1강 StateGraph 기본 파이프라인](https://app.notion.com/p/89bd7350d19282c4aa1d813da688ef55)

- 그래프 전체가 공유하는 데이터가 상태다. 교안 실습처럼 `TypedDict`로 정의한다.
- 노드는 상태를 받아서 **바꾼 필드만** `dict`로 돌려준다. LangGraph가 그 dict를 기존 상태에 합친다. 노드가 상태 전체를 복사해서 돌려줄 필요가 없다.
- 그래서 상태의 각 필드는 "어느 노드가 채우는가"로 읽을 수 있다. 예를 들어 `transcript`, `subject`, `body`는 `process_audio`가, `contact_action`은 `sync_contacts`가 채운다.

### 상태에는 기본 타입만 둔다

상태는 4단계부터 체크포인터가 DB에 저장했다가 다시 읽는다. `EmailDraft` 같은 우리 클래스를 상태에 넣으면, 지금 버전의 LangGraph는 읽을 때 이런 경고를 낸다(설치 버전으로 직접 확인).

```text
Deserializing unregistered type voice_mail.domain.mail.EmailDraft from checkpoint. This will be blocked in a future version.
```

그래서 상태에는 `str`, `int`, `bool`, `None`, `list`, `dict`만 둔다. 노드 안에서만 도메인 객체(`EmailDraft`, `DraftReview`)로 바꿔 규칙을 검사하고, 돌려줄 때는 다시 기본 타입으로 푼다. `nodes.py`의 `_facts()`, `_draft()`가 그 변환을 맡는다.

### 값 객체: 잘못된 값으로는 만들어지지 않는다

- `@dataclass(frozen=True)`는 만든 뒤 값을 바꿀 수 없는 객체다. 교안 실습1의 `ApprovalDecision`과 같은 방식이다.
- `__post_init__`에서 규칙을 검사하면 **형식이 틀린 이메일, 1~5 밖의 점수는 객체로 존재할 수 없다.** 모델이 6점을 돌려줘도 `DraftReview`를 만드는 순간 막힌다.
- 수신자를 정하는 규칙(`decide_contact`)은 DB를 모르는 순수 함수로 둔다. 입력만 주면 결과가 나오니 테스트하기 쉽다.

### 포트(Protocol)와 가짜 어댑터

교안: Ch5 [실습1](https://app.notion.com/p/aa1d7350d1928352826e018a6c4a0a53)의 `domain/service/*.py` (Protocol 기반 도메인 인터페이스)

- 노드가 `get_llm()`을 직접 부르면, 테스트할 때도 진짜 모델을 불러야 한다.
- 그래서 노드가 쓰는 기능을 **포트(Protocol)**로 정의한다. 포트는 "이런 메서드가 있어야 한다"는 약속이다.
  - `AudioTranscriber`: 음성 전사
  - `MailWriter`: 추출·검수·보완
  - `ContactRepository`: 주소록
  - `MailSender`: 발송
- 노드 모음(`VoiceMailNodes`)은 생성자로 포트 구현체를 받는다. 테스트에서는 가짜를, 3단계부터는 실제 모델 구현을 넣는다.
- 교안 실습1은 노드 함수 안에서 `get_llm()`을 직접 부른다. 이 프로젝트는 단계별로 테스트하며 진행하므로 주입 방식을 쓴다.

## 코드

타이핑 순서는 "의존받는 파일 먼저"다. 도메인 → 인프라 → 테스트 순서로 간다.

### 1. `src/voice_mail/domain/enums.py` — 새 파일

상태 문자열을 코드 곳곳에 직접 쓰면 오타를 잡을 수 없다. `StrEnum`은 문자열과 그대로 비교할 수 있는 열거형이다.

```py
from enum import StrEnum

class MailStatus(StrEnum):
    SENT = "SENT"                    # 모의 발송 완료
    NEEDS_CONTACT = "NEEDS_CONTACT"  # 수신자 이메일을 확정하지 못해 발송하지 않음

class ContactAction(StrEnum):
    MATCHED = "MATCHED"        # 주소록에 있던 연락처를 그대로 사용
    CREATED = "CREATED"        # 음성에 나온 이메일로 새로 등록
    UPDATED = "UPDATED"        # 음성에 나온 이메일로 기존 연락처 갱신
    UNRESOLVED = "UNRESOLVED"  # 이메일을 알 수 없음
```

### 2. `src/voice_mail/domain/mail.py` — 새 파일

메일 업무의 규칙이 모두 여기 있다. 통과 점수(4)와 보완 한도(2)도 상수로 한곳에 둔다.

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
    # 0명이면 주소를 모르고, 2명 이상이면 누구인지 모른다. (동명이인은 11단계에서 사람에게 묻는다)
    return ContactDecision(ContactAction.UNRESOLVED, None)
```

### 3. `src/voice_mail/domain/state.py` — 새 파일

```py
from typing import TypedDict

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
    quality_passed: bool
    send_result: str
    status: str
```

### 4. `src/voice_mail/domain/service/ports.py` — 새 파일

`@runtime_checkable`은 Protocol을 `isinstance()` 검사에 쓸 수 있게 한다(교안 실습1 설명 참고). 메서드 이름이 있는지만 보고 시그니처는 검사하지 않는다.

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
```

### 5. `src/voice_mail/infrastructure/memory/contact_repository.py` — 새 파일

DB가 없는 동안 쓰는 메모리 주소록이다. `ContactRepository` 포트를 상속하지 않아도 메서드 이름과 모양이 같으면 포트 자리에 들어갈 수 있다(구조적 타이핑).

```py
from voice_mail.domain.mail import Contact, EmailAddress

class InMemoryContactRepository:
    """프로세스 메모리에 두는 주소록 (4단계에서 PostgreSQL 구현으로 바꾼다)"""

    def __init__(self, contacts: list[Contact] | None = None):
        self._contacts: list[Contact] = list(contacts or [])

    async def find_by_name(self, name: str) -> list[Contact]:
        return [c for c in self._contacts if c.name == name]

    async def add(self, contact: Contact) -> None:
        self._contacts.append(contact)

    async def change_email(self, name: str, email: EmailAddress) -> None:
        self._contacts = [Contact(c.name, email) if c.name == name else c for c in self._contacts]
```

### 6. `src/voice_mail/infrastructure/memory/mail_sender.py` — 새 파일

```py
from shared.core.logger import get_logger

logger = get_logger(__file__)

class LoggingMailSender:
    """실제로 보내지 않고 로그만 남기는 발송기 (7단계에서 MCP 도구로 바꾼다)"""

    async def send(self, thread_id: str, to: str, subject: str, body: str) -> str:
        logger.info("[모의 발송] thread=%s to=%s subject=%s", thread_id, to, subject)
        return f"simulated_sent:{thread_id}"
```

### 7. `src/voice_mail/infrastructure/langgraph/nodes.py` — 새 파일

노드는 `async def`다. 모델·DB 호출은 기다리는 시간이 길어서, 그동안 서버가 다른 요청을 처리할 수 있게 비동기로 짠다. 그래프는 `ainvoke`로 실행한다.

`sync_contacts`는 이메일을 확정하지 못하면 `status`를 `NEEDS_CONTACT`로 남긴다. 1단계에서는 아직 이 값을 보고 멈추는 분기가 없다(2단계에서 붙인다).

```py
from voice_mail.domain.enums import ContactAction, MailStatus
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
        return {"quality_score": review.score, "feedback": review.feedback}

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
```

### 8. `src/voice_mail/infrastructure/langgraph/workflow.py` — 새 파일

교안 실습처럼 빌더(`StateGraph`)만 만들어 돌려주고, `compile()`은 쓰는 쪽에서 한다. 체크포인터를 붙일지 말지를 쓰는 쪽이 정할 수 있게 하기 위해서다.

노드 이름(`"process_audio"`)은 그래프 안에서 쓰는 이름이고, 실제 실행할 함수는 `nodes.process_audio`(바운드 메서드)다.

```py
from langgraph.graph import END, START, StateGraph
from voice_mail.domain.state import VoiceMailState
from voice_mail.infrastructure.langgraph.nodes import VoiceMailNodes

def build_workflow_graph(nodes: VoiceMailNodes) -> StateGraph:
    builder = StateGraph(VoiceMailState)

    builder.add_node("process_audio", nodes.process_audio)
    builder.add_node("sync_contacts", nodes.sync_contacts)
    builder.add_node("critique_draft", nodes.critique_draft)
    builder.add_node("send_email", nodes.send_email)

    # 1단계는 분기 없는 직선 그래프
    builder.add_edge(START, "process_audio")
    builder.add_edge("process_audio", "sync_contacts")
    builder.add_edge("sync_contacts", "critique_draft")
    builder.add_edge("critique_draft", "send_email")
    builder.add_edge("send_email", END)

    return builder
```

### 9. `tests/fakes.py` — 새 파일

테스트용 가짜 어댑터다. `ScriptedMailWriter`는 검수 점수를 정해 둔 순서대로 돌려준다. 2단계에서 `[2, 3, 4]`처럼 넣어 루프를 시험한다.

```py
from voice_mail.domain.mail import DraftReview, EmailDraft, MailFacts

class FakeTranscriber:
    def __init__(self, transcript: str):
        self.transcript = transcript

    async def transcribe(self, audio_path: str) -> str:
        return self.transcript

class ScriptedMailWriter:
    """검수 점수를 정해 둔 순서대로 돌려주는 가짜 작성기"""

    def __init__(self, facts: MailFacts, scores: list[int]):
        self.facts = facts
        self.scores = list(scores)
        self.refine_calls = 0

    async def extract(self, transcript: str) -> tuple[MailFacts, EmailDraft]:
        return self.facts, EmailDraft("회의 안건 요청", "회의 안건을 보내 주세요.")

    async def critique(self, facts: MailFacts, draft: EmailDraft) -> DraftReview:
        return DraftReview(self.scores.pop(0), "기한을 본문에 명시하세요.")

    async def refine(self, facts: MailFacts, draft: EmailDraft, review: DraftReview) -> EmailDraft:
        self.refine_calls += 1
        return EmailDraft(draft.subject, f"{draft.body} (보완 {self.refine_calls}회)")

class RecordingMailSender:
    def __init__(self):
        self.sent: list[dict] = []

    async def send(self, thread_id: str, to: str, subject: str, body: str) -> str:
        self.sent.append({"thread_id": thread_id, "to": to, "subject": subject, "body": body})
        return f"simulated_sent:{thread_id}"
```

### 10. `tests/test_stage1_fixed_run.py` — 새 파일

`asyncio_mode = "auto"`(0단계 설정) 덕분에 `async def` 테스트에 데코레이터를 붙이지 않아도 된다.

```py
import pytest
from fakes import FakeTranscriber, RecordingMailSender, ScriptedMailWriter
from voice_mail.domain.mail import Contact, DomainError, DraftReview, EmailAddress, MailFacts
from voice_mail.infrastructure.langgraph.nodes import VoiceMailNodes
from voice_mail.infrastructure.langgraph.workflow import build_workflow_graph
from voice_mail.infrastructure.memory.contact_repository import InMemoryContactRepository

FACTS = MailFacts(recipient_name="김민수", recipient_email=None, purpose="회의 안건 요청", deadline="12월 7일 오후 3시")

def initial_state(thread_id: str) -> dict:
    return {"thread_id": thread_id, "audio_path": "sample.wav", "iteration_count": 0}

def test_value_objects_reject_invalid_values():
    with pytest.raises(DomainError):
        EmailAddress("not-an-email")
    with pytest.raises(DomainError):
        DraftReview(6, "범위 밖")
    assert EmailAddress(" Minsu@Example.com ").value == "minsu@example.com"

async def test_fixed_run_sends_once_with_score_4():
    contacts = InMemoryContactRepository([Contact("김민수", EmailAddress("minsu@example.com"))])
    sender = RecordingMailSender()
    nodes = VoiceMailNodes(FakeTranscriber("김민수 님께 ..."), ScriptedMailWriter(FACTS, [4]), contacts, sender)
    graph = build_workflow_graph(nodes).compile()

    result = await graph.ainvoke(initial_state("t-1"))

    assert result["recipient_email"] == "minsu@example.com"
    assert result["contact_action"] == "MATCHED"
    assert result["deadline"] == "12월 7일 오후 3시"
    assert result["quality_score"] == 4
    assert result["iteration_count"] == 0
    assert result["quality_passed"] is True
    assert result["status"] == "SENT"
    assert len(sender.sent) == 1
```

## 확인하기

```powershell
uv run pytest -v
```

기대 결과:

```text
tests/test_stage1_fixed_run.py::test_value_objects_reject_invalid_values PASSED
tests/test_stage1_fixed_run.py::test_fixed_run_sends_once_with_score_4 PASSED
2 passed
```

테스트가 통과하면 표를 채워 본다. 답은 `nodes.py`에 있다.

| 필드 | 채우는 노드 |
| --- | --- |
| `transcript`, `subject`, `body`, `deadline` | ? |
| `contact_action`, 확정된 `recipient_email` | ? |
| `quality_score`, `feedback` | ? |
| `quality_passed`, `send_result`, `status` | ? |

## 자주 막히는 곳

- **`ModuleNotFoundError: No module named 'voice_mail'`.** `pyproject.toml`의 `pythonpath = ["src"]`가 빠졌는지 본다.
- **`ModuleNotFoundError: No module named 'fakes'`.** pytest는 테스트 파일이 있는 `tests/`를 import 경로에 넣어 주므로 `fakes.py`가 `tests/` 바로 아래에 있어야 한다.
- **`async def` 테스트가 skip되거나 경고가 난다.** `asyncio_mode = "auto"` 설정이 빠졌다.
- **값이 사라진다(테스트에서 필드가 비어 있다).** 노드가 돌려준 dict의 키에 오타가 있으면 LangGraph는 오류 없이 그 키를 **버린다**(설치 버전으로 직접 확인). 키 이름이 `VoiceMailState`의 필드와 똑같은지 본다.
- **`KeyError: 'recipient_name'`.** 아직 어느 노드도 채우지 않은 필드를 `state["..."]`로 읽었다. 노드 순서나 초기 상태를 확인한다.
