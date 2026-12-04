# 9단계. 챌린지: 검수 이중화 (코드 규칙 + LLM)

> **완료 기준:** `uv run pytest`가 누적 30개 통과한다. 본문에 기한이나 받는 사람 이름이 빠진 초안은 LLM이 5점을 줘도 3점으로 묶이고, 피드백 맨 앞에 무엇이 빠졌는지가 붙는다. 규칙을 지킨 초안은 LLM 점수가 그대로 남는다.

## 이 단계의 문제

- 지금 검수는 LLM 한 번이다. LLM은 같은 초안에도 점수가 흔들리고, 기한이 빠진 초안에 4점을 줄 때도 있다. 4점이면 그대로 발송된다.
- 그런데 "기한이 본문에 있나", "받는 사람 이름이 있나"는 **문자열만 보면 판단되는** 규칙이다. 이런 건 LLM에게 맡기지 않고 코드로 확실히 막는다.
- 두 검사를 합치는 방법은 하나로 정한다. **LLM 점수를 먼저 받고, 규칙을 하나라도 어기면 점수를 3점 이하로 낮춘다.** 합격선이 4점이므로 규칙을 어긴 초안은 절대 통과하지 못하고 보완 루프로 간다.

```mermaid
flowchart LR
    N[critique_draft 노드] --> W[RuleCheckedMailWriter.critique]
    W --> L[안쪽 LlmMailWriter.critique<br/>LLM 점수 1~5]
    L --> R{check_rules<br/>기한·이름}
    R -->|위반 없음| K[LLM 점수 그대로]
    R -->|위반 있음| C["min(점수, 3)<br/>피드백 앞에 위반 내용"]
```

## 개념 노트

### 규칙은 도메인의 순수 함수로

교안: Ch4 [4장 3강 Critique-Revise](https://app.notion.com/p/4f3d7350d192825ebc5e012266613e0e), Ch5 [2장 3강](https://app.notion.com/p/ed3d7350d1928267b844816fa0c25cc2)

- `domain/rules.py`의 `check_rules(facts, draft)`는 LLM도 DB도 모른다. 같은 입력이면 언제나 같은 결과를 돌려주므로 테스트하기 쉽다.
- 결과는 "어긴 규칙의 설명 문장" 리스트다. 이 문장이 그대로 피드백 앞에 붙어서 보완 노드(`refine_draft`)의 LLM이 무엇을 고쳐야 하는지 읽는다.
- 기한은 띄어쓰기를 지우고 비교한다. `12월 7일 오후 3시`와 `12월7일 오후3시`는 같은 기한으로 본다. `12/7`처럼 표기 자체가 다르면 누락으로 본다. 코드에 `shortcut:` 주석으로 한계를 적어 두었다.
- 추출 단계에서 기한이 없던 메모(`deadline=None`)는 기한 규칙을 건너뛴다. 없는 기한을 요구하면 모든 초안이 떨어진다.

### 노드를 고치지 않고 데코레이터로 끼운다

- `RuleCheckedMailWriter`는 `MailWriter` 포트를 구현하면서 안쪽에 진짜 `MailWriter`를 하나 들고 있다. `extract`, `refine`은 그대로 넘기고 `critique`만 LLM 점수 뒤에 규칙을 덧씌운다.
- 그래서 노드, 그래프, 1~8단계 테스트는 한 줄도 안 바뀐다. 바뀌는 곳은 wiring의 `writer=RuleCheckedMailWriter(LlmMailWriter(get_llm()))` 한 줄이다.
- 이 클래스는 도메인 포트와 도메인 규칙만 쓰므로 `domain/service/`에 둔다. 외부 라이브러리를 import하지 않는다.

### 규칙이 계속 실패하면?

- 보완 2회 한도는 그대로다. 규칙을 못 맞춘 초안은 2번 보완 뒤 `quality_passed=False`로 발송된다(2단계에서 정한 동작). 결과 화면에 "합격선 미달로 발송됨"이 보인다.
- 실패한 채로 보내는 것이 싫다면 10단계 승인 단계에서 사람이 반려한다.

### 이 단계가 못 막는 것

- 3단계에서 본 것처럼 말로 불러 준 이메일이 잘못 전사될 수 있다(`minsu` → `minsoo`). 이건 초안 문장을 봐서는 알 수 없다. 10단계에서 승인자가 받는 주소를 눈으로 확인하고 고치게 한다.

## 코드

### 1. `src/voice_mail/domain/rules.py` — 새 파일

```py
"""LLM 검수와 따로 도는 코드 규칙. 같은 초안이면 언제나 같은 결과가 나온다."""
from voice_mail.domain.mail import DraftReview, EmailDraft, MailFacts

RULE_CAP_SCORE = 3   # 규칙을 하나라도 어기면 LLM 점수와 관계없이 이 점수를 넘지 못한다 (합격선 4 미만)


def _squash(text: str) -> str:
    return "".join(text.split())


def check_rules(facts: MailFacts, draft: EmailDraft) -> list[str]:
    """어긴 규칙을 사람이 읽을 문장으로 돌려준다. 빈 리스트면 통과."""
    problems = []
    # 띄어쓰기만 다른 것은 같은 기한으로 본다.
    # shortcut: "12월 7일"과 "12/7"처럼 표기가 다르면 누락으로 본다, 날짜 파서가 필요해지면 교체
    if facts.deadline and _squash(facts.deadline) not in _squash(draft.body):
        problems.append(f"본문에 기한 '{facts.deadline}'이 그대로 들어 있지 않습니다.")
    if facts.recipient_name and facts.recipient_name not in draft.body:
        problems.append(f"본문에 받는 사람 이름 '{facts.recipient_name}'이 없습니다.")
    return problems


def apply_rules(review: DraftReview, problems: list[str]) -> DraftReview:
    """규칙 위반이 있으면 점수를 RULE_CAP_SCORE 이하로 낮추고 위반 내용을 피드백 앞에 붙인다."""
    if not problems:
        return review
    return DraftReview(min(review.score, RULE_CAP_SCORE), " ".join([*problems, review.feedback]))
```

### 2. `src/voice_mail/domain/service/rule_checked_writer.py` — 새 파일

```py
from voice_mail.domain.mail import DraftReview, EmailDraft, MailFacts
from voice_mail.domain.rules import apply_rules, check_rules
from voice_mail.domain.service.ports import MailWriter


class RuleCheckedMailWriter:
    """MailWriter를 감싸서 검수 결과에 코드 규칙을 덧씌우는 데코레이터.

    추출·보완은 안쪽 작성기에 그대로 맡기고, critique만 LLM 점수 → 규칙 순서로 거친다.
    노드와 그래프는 MailWriter 포트만 알기 때문에 바뀌지 않는다.
    """

    def __init__(self, inner: MailWriter):
        self._inner = inner

    async def extract(self, transcript: str) -> tuple[MailFacts, EmailDraft]:
        return await self._inner.extract(transcript)

    async def critique(self, facts: MailFacts, draft: EmailDraft) -> DraftReview:
        review = await self._inner.critique(facts, draft)
        return apply_rules(review, check_rules(facts, draft))

    async def refine(self, facts: MailFacts, draft: EmailDraft, review: DraftReview) -> EmailDraft:
        return await self._inner.refine(facts, draft, review)
```

### 3. `src/wiring/voice_mail.py` — 전체 교체

작성기를 `RuleCheckedMailWriter`로 감쌌다.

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
    build_workflow_graph(nodes),
    checkpointer_factory=lambda: AsyncPostgresSaver(db_manager.pool),
    # 실행할 때마다 부른다. Langfuse가 꺼져 있으면 빈 목록이라 추적 없이 돈다.
    callbacks_factory=get_langfuse_callback,
)
service = VoiceMailApplicationService(engine, LocalAudioStorage(settings.upload_dir))


def wire_voice_mail_dependencies(app: FastAPI) -> None:
    app.dependency_overrides[provide_voice_mail_service] = lambda: service
```

### 4. `tests/test_stage9_rules.py` — 새 파일

마지막 테스트는 그래프 전체를 돈다. 가짜 작성기의 초안에는 기한과 이름이 없으므로, LLM 자리에서 5점을 계속 줘도 3점으로 묶여 보완 2회 뒤 미달로 발송된다.

```py
from fakes import FakeTranscriber, RecordingMailSender, ScriptedMailWriter
from langgraph.checkpoint.memory import InMemorySaver
from voice_mail.domain.mail import Contact, DraftReview, EmailAddress, EmailDraft, MailFacts
from voice_mail.domain.rules import check_rules
from voice_mail.domain.service.rule_checked_writer import RuleCheckedMailWriter
from voice_mail.infrastructure.langgraph.nodes import VoiceMailNodes
from voice_mail.infrastructure.langgraph.workflow import build_workflow_graph
from voice_mail.infrastructure.memory.contact_repository import InMemoryContactRepository

FACTS = MailFacts("김민수", None, "회의 안건 요청", "12월 7일 오후 3시")
GOOD = EmailDraft("회의 안건 요청", "김민수 님, 회의 안건을 12월 7일 오후 3시까지 보내 주세요.")


def test_rules_pass_and_ignore_spacing():
    assert check_rules(FACTS, GOOD) == []
    assert check_rules(FACTS, EmailDraft("s", "김민수 님, 12월7일 오후3시까지 부탁드립니다.")) == []


def test_rules_find_missing_deadline_and_name():
    problems = check_rules(FACTS, EmailDraft("s", "회의 안건을 보내 주세요."))
    assert len(problems) == 2
    assert "기한" in problems[0]
    assert "김민수" in problems[1]


def test_no_deadline_in_facts_means_no_deadline_rule():
    facts = MailFacts("김민수", None, "인사", None)
    assert check_rules(facts, EmailDraft("s", "김민수 님, 안녕하세요.")) == []


async def test_llm_five_is_capped_when_deadline_missing():
    writer = RuleCheckedMailWriter(ScriptedMailWriter(FACTS, [5]))

    review = await writer.critique(FACTS, EmailDraft("s", "김민수 님, 회의 안건을 보내 주세요."))

    assert review.score == 3
    assert review.feedback.startswith("본문에 기한")


async def test_good_draft_keeps_llm_score():
    writer = RuleCheckedMailWriter(ScriptedMailWriter(FACTS, [5]))
    assert await writer.critique(FACTS, GOOD) == DraftReview(5, "기한을 본문에 명시하세요.")


async def test_graph_refines_until_limit_when_rule_keeps_failing():
    # 가짜 작성기 초안에는 기한·이름이 없다. LLM은 계속 5점을 줘도 규칙 때문에 3점으로 묶인다.
    inner = ScriptedMailWriter(FACTS, [5, 5, 5])
    sender = RecordingMailSender()
    contacts = InMemoryContactRepository([Contact("김민수", EmailAddress("minsu@example.com"))])
    nodes = VoiceMailNodes(FakeTranscriber("전사문"), RuleCheckedMailWriter(inner), contacts, sender)
    graph = build_workflow_graph(nodes).compile(checkpointer=InMemorySaver())

    out = await graph.ainvoke({"thread_id": "rule-1", "audio_path": "x.wav", "iteration_count": 0}, {"configurable": {"thread_id": "rule-1"}})

    assert out["quality_score"] == 3
    assert out["iteration_count"] == 2      # 보완 한도까지
    assert out["quality_passed"] is False   # 한도 도달로 발송은 하되 미달 표시
    assert len(sender.sent) == 1
```

## 확인하기

```powershell
uv run pytest
```

```text
30 passed
```

실제 모델로 볼 때는 결과 화면이나 이력에서 점수와 보완 횟수를 본다. 검증 때 실제 Luna로 "이서준 님에게 12월 9일 오전 10시까지 분기 보고서 초안" 메모를 돌리면 다음과 같았다.

| 항목 | 값 |
| --- | --- |
| 추출된 기한 | `12월 9일 오전 10시까지` |
| 본문 | "안녕하세요, 이서준 님. 분기 보고서 초안을 12월 9일 오전 10시까지 보내 주실 수 있을까요? 감사합니다." |
| 점수 / 보완 / 합격 | 5 / 0회 / `True` (규칙 통과) |

Luna가 기한 문구를 그대로 옮겨 쓰기 때문에 정상 메모에서는 규칙이 걸리지 않는다. 규칙이 걸리는 경로는 위 테스트가 확인한다.

## 자주 막히는 곳

| 증상 | 원인 | 해결 |
| --- | --- | --- |
| 1~8단계 테스트가 갑자기 3점으로 실패 | 테스트에서도 작성기를 감쌈 | 감싸는 곳은 wiring 한 군데. 기존 테스트는 그대로 둔다 |
| 모든 실제 메일이 3점으로 묶임 | 추출한 기한 문구와 본문 표기가 다름 (예: `12/7` vs `12월 7일`) | 추출·보완 프롬프트의 "기한 문구를 그대로 쓴다" 조건 확인, 필요하면 비교 규칙 보강 |
| `DomainError: 검수 점수는 1~5 정수` | `min()` 대신 직접 계산하다 0점이 나옴 | `min(review.score, RULE_CAP_SCORE)` |
