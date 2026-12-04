# 2단계. 보완 루프와 실행 이력

> **완료 기준:** `uv run pytest`가 누적 8개 통과한다. 점수 `2→4`, `2→3→4`, `2→3→3` 세 경로가 각각 보완 1·2·2회 뒤 발송되고, 수신자를 모르면 발송하지 않으며, `thread_id`별로 실행 이력을 읽을 수 있다.

## 이 단계의 문제

1단계 그래프는 직선이라 두 가지가 안 된다.

1. **점수가 낮아도 그대로 발송한다.** 명세는 3점 이하면 초안을 보완해 다시 검수하라고 한다(최대 2회).
2. **수신자 이메일을 모르는데도 발송 노드까지 간다.** `sync_contacts`가 `NEEDS_CONTACT`를 남겨도 다음 노드로 그냥 넘어간다.

그리고 실행이 끝나면 상태가 사라져서, 어떤 점수를 거쳐 발송됐는지 나중에 볼 수 없다. 이번 단계에서 분기, 순환, 체크포인터를 붙인다.

```mermaid
flowchart TD
    S([START]) --> A[process_audio] --> C[sync_contacts]
    C -->|이메일 확정| Q[critique_draft]
    C -->|NEEDS_CONTACT| E([END])
    Q -->|4점 이상| M[send_email]
    Q -->|3점 이하, 보완 2회 미만| R[refine_draft]
    R --> Q
    Q -->|보완 2회 도달| M
    M --> E
```

## 개념 노트

### 조건부 엣지: 라우터 함수가 다음 노드를 고른다

교안: Ch5 [1장 5강 조건부 엣지와 동적 라우팅](https://app.notion.com/p/62bd7350d1928398a1c981aaea1e8907), [2장 2강 조건부 분기 파이프라인](https://app.notion.com/p/eb9d7350d19282569797819b3369368d)

- `add_conditional_edges(출발 노드, 라우터 함수, 경로 표)` 형식이다.
- 라우터는 상태를 **읽기만** 하고 문자열 하나를 돌려준다. 경로 표가 그 문자열을 실제 노드 이름(또는 `END`)으로 바꾼다.
- 라우터는 상태를 바꾸지 않는다. 바꿔도 반영되지 않는다. 상태를 바꾸는 건 노드의 일이다.
- 경로 표를 주면 그래프 그림(mermaid)에 갈 수 있는 길이 모두 그려진다. 교안 5장 2강에서 경로 표 없이 그린 그림에 분기 노드가 빠졌던 이유다.

### 순환과 반복 횟수: 루프는 상태로 멈춘다

교안: Ch5 [1장 6강 순환과 루프 제어](https://app.notion.com/p/8e4d7350d19283319f4d0176a456d6a6), [2장 3강 자가 수정 순환 루프](https://app.notion.com/p/ed3d7350d1928267b844816fa0c25cc2), Ch4 [4장 3강 Critique-Revise 패턴](https://app.notion.com/p/4f3d7350d192825ebc5e012266613e0e)

- `refine_draft → critique_draft` 엣지가 순환을 만든다.
- 교안 2장 3강의 자가 수정 루프에는 반복 횟수가 없고, `invoke(..., config={"recursion_limit": 10})`로만 막는다. 이 프로젝트는 그렇게 하지 않는다.
  - 명세가 "최대 2회"를 요구한다. 한도에 닿으면 발송으로 **분기**해야 하는데, `recursion_limit`에 닿으면 `GraphRecursionError`로 실행이 **실패**한다.
  - 설치된 langgraph 1.2.25의 기본 `recursion_limit`은 **10007**이다(`langgraph/_internal/_config.py`). 흔히 알려진 25는 `langchain_core`의 값이다. 루프에 버그가 있으면 모델을 수천 번 부를 수 있다.
- 그래서 `iteration_count`를 상태에 두고, `refine_draft`가 1씩 올리고, 라우터가 2에서 멈춘다.
- 분기 조건은 명세 Step 3 그대로다: `quality_score >= 4` 이거나 `iteration_count >= 2`면 발송. 2회 보완 후에도 3점 이하면 점수와 관계없이 발송하고 `quality_passed=False`를 남긴다(PLAN.md의 결정 사항).

### 리듀서: 덮어쓰지 않고 쌓는다

교안: Ch5 [2장 5강 복합 상태 관리와 Reducer](https://app.notion.com/p/d84d7350d19282c0959e81975d52242d)

- 기본적으로 노드가 돌려준 값은 기존 값을 **덮어쓴다.** `quality_score`는 마지막 점수만 남는다.
- `Annotated[list[dict], operator.add]`처럼 리듀서를 붙이면 노드가 돌려준 리스트가 기존 리스트 **뒤에 이어 붙는다.**
- `review_history`에 검수마다 `{"iteration", "score", "feedback"}`를 쌓으면, 최종 상태 하나만 봐도 `2 → 3 → 4`처럼 점수의 흐름이 보인다.

### 체크포인터와 `thread_id`, 실행 이력

교안: Ch5 [3장 1강 체크포인터](https://app.notion.com/p/0f9d7350d19283b3b96f01a7287ec6a7), [3장 5강 Time Travel](https://app.notion.com/p/6add7350d192820c91a381f4810775b3)

- `compile(checkpointer=...)`로 체크포인터를 붙이면 **노드가 끝날 때마다** 상태 스냅샷(체크포인트)이 저장된다.
- 체크포인트는 `config={"configurable": {"thread_id": ...}}`의 `thread_id`별로 따로 쌓인다. 음성 메일 한 건 = `thread_id` 하나다.
- `aget_state(config)`는 최신 스냅샷, `aget_state_history(config)`는 모든 스냅샷을 **최신순**으로 준다. 스냅샷의 `.values`가 그 시점의 상태, `.next`가 다음에 실행할 노드다. `.next == ()`면 끝까지 실행된 것이다.
- 이번 단계는 메모리에 저장하는 `InMemorySaver`를 쓴다. 프로세스가 끝나면 사라진다. 4단계에서 PostgreSQL로 바꾼다.
- 교안의 `MemorySaver`는 설치 소스에서 `MemorySaver = InMemorySaver  # Kept for backwards compatibility`로 남아 있는 옛 이름이다. 정식 이름인 `InMemorySaver`를 쓴다.
- 비동기 그래프이므로 교안 3장의 `get_state`, `get_state_history` 대신 `aget_state`, `aget_state_history`를 쓴다(실습1 엔진과 같다).

## 코드

### 1. `src/voice_mail/domain/state.py` — 전체 교체

`operator.add` 리듀서를 붙인 `review_history`를 추가한다.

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
```

### 2. `src/voice_mail/infrastructure/langgraph/nodes.py` — `critique_draft` 교체, `refine_draft` 추가

`critique_draft`는 `review_history`에 한 건을 돌려준다(리스트 하나짜리). 리듀서가 기존 이력 뒤에 붙인다. `refine_draft`는 `MailFacts`를 그대로 넘겨 수신자와 기한을 바꾸지 못하게 하고, 제목·본문만 받아 온다.

```py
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
```

### 3. `src/voice_mail/infrastructure/langgraph/workflow.py` — 전체 교체

라우터 두 개와 순환 엣지를 추가한다. 숫자 4와 2를 직접 쓰지 않고 도메인 상수(`PASSING_SCORE`, `MAX_REFINEMENTS`)를 가져온다. 규칙이 바뀌어도 `mail.py` 한 곳만 고치면 된다.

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

def build_workflow_graph(nodes: VoiceMailNodes) -> StateGraph:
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
        {"send_email": "send_email", "refine_draft": "refine_draft"},
    )
    builder.add_edge("refine_draft", "critique_draft")  # 순환: 보완 후 다시 검수
    builder.add_edge("send_email", END)

    return builder
```

`route_after_contacts`가 `state["status"]`가 아니라 `state.get("status")`인 이유: 이메일이 확정되면 `sync_contacts`는 `status`를 채우지 않는다. 아직 없는 필드를 `[]`로 읽으면 `KeyError`다.

### 4. `tests/test_stage2_refine_loop.py` — 새 파일

`pytest.mark.parametrize`로 점수 세 경로를 한 테스트 함수로 돌린다. 초기 상태에 `review_history: []`를 넣어 리듀서가 이어 붙일 빈 리스트를 준다.

```py
import pytest
from fakes import FakeTranscriber, RecordingMailSender, ScriptedMailWriter
from langgraph.checkpoint.memory import InMemorySaver
from voice_mail.domain.mail import Contact, EmailAddress, MailFacts
from voice_mail.infrastructure.langgraph.nodes import VoiceMailNodes
from voice_mail.infrastructure.langgraph.workflow import build_workflow_graph
from voice_mail.infrastructure.memory.contact_repository import InMemoryContactRepository

FACTS = MailFacts(recipient_name="김민수", recipient_email=None, purpose="회의 안건 요청", deadline="12월 7일 오후 3시")

def build(scores: list[int], facts: MailFacts = FACTS, contacts: list[Contact] | None = None):
    repo = InMemoryContactRepository(contacts if contacts is not None else [Contact("김민수", EmailAddress("minsu@example.com"))])
    sender = RecordingMailSender()
    nodes = VoiceMailNodes(FakeTranscriber("전사문"), ScriptedMailWriter(facts, scores), repo, sender)
    graph = build_workflow_graph(nodes).compile(checkpointer=InMemorySaver())
    return graph, sender, repo

def start(thread_id: str) -> dict:
    return {"thread_id": thread_id, "audio_path": "sample.wav", "iteration_count": 0, "review_history": []}

def config(thread_id: str) -> dict:
    return {"configurable": {"thread_id": thread_id}}

@pytest.mark.parametrize(
    ("scores", "refinements", "passed"),
    [([2, 4], 1, True), ([2, 3, 4], 2, True), ([2, 3, 3], 2, False)],
)
async def test_refine_loop_paths(scores, refinements, passed):
    graph, sender, _ = build(scores)

    result = await graph.ainvoke(start("t-loop"), config("t-loop"))

    assert result["iteration_count"] == refinements
    assert [r["score"] for r in result["review_history"]] == scores
    assert result["quality_passed"] is passed
    assert result["status"] == "SENT"      # 명세대로 2회 보완 후에는 점수와 관계없이 발송
    assert len(sender.sent) == 1

async def test_unknown_recipient_is_not_sent():
    graph, sender, _ = build([4], contacts=[])

    result = await graph.ainvoke(start("t-unknown"), config("t-unknown"))

    assert result["status"] == "NEEDS_CONTACT"
    assert result["contact_action"] == "UNRESOLVED"
    assert sender.sent == []

async def test_spoken_email_registers_new_contact():
    facts = MailFacts("이영희", "younghee@example.com", "견적서 요청", None)
    graph, sender, repo = build([4], facts=facts, contacts=[])

    result = await graph.ainvoke(start("t-new"), config("t-new"))

    assert result["contact_action"] == "CREATED"
    assert [c.email.value for c in await repo.find_by_name("이영희")] == ["younghee@example.com"]
    assert sender.sent[0]["to"] == "younghee@example.com"

async def test_history_is_kept_per_thread():
    graph, _, _ = build([2, 4, 4])
    await graph.ainvoke(start("t-a"), config("t-a"))
    await graph.ainvoke(start("t-b"), config("t-b"))

    latest = await graph.aget_state(config("t-a"))
    history = [s async for s in graph.aget_state_history(config("t-a"))]

    assert latest.values["iteration_count"] == 1
    assert latest.next == ()                       # 끝까지 실행됨
    assert history[0].values == latest.values      # 최신 체크포인트가 맨 앞
    assert len(history) > 1
    assert (await graph.aget_state(config("t-b"))).values["iteration_count"] == 0
```

마지막 테스트의 점수 `[2, 4, 4]`는 두 스레드가 한 작성기를 나눠 쓴다. `t-a`가 2→4(보완 1회)를 쓰고, `t-b`가 남은 4(보완 0회)를 쓴다.

## 확인하기

```powershell
uv run pytest -v
```

기대 결과: 1단계 2개와 이번 단계 6개(파라미터 3개 포함)가 모두 통과한다.

```text
8 passed
```

그래프 모양을 눈으로 확인하고 싶다면 mermaid 문자열을 출력해 [mermaid.live](https://mermaid.live)에 붙여 본다.

```powershell
$env:PYTHONPATH = "src"; uv run python -c "from voice_mail.infrastructure.langgraph.nodes import VoiceMailNodes; from voice_mail.infrastructure.langgraph.workflow import build_workflow_graph; print(build_workflow_graph(VoiceMailNodes(None, None, None, None)).compile().get_graph().draw_mermaid())"
```

그림만 볼 것이라 노드에 넣을 어댑터는 `None`으로 둔다. 출력에서 점선(`-.->`)이 조건부 엣지이고, `sync_contacts -. end .-> __end__`처럼 경로 표의 키가 화살표 이름으로 보인다.

### 흐름을 눈으로 보기 (선택)

테스트는 "맞다/틀리다"만 알려 준다. 노드가 하나 끝날 때마다 상태의 어느 칸이 바뀌는지 직접 보고 싶으면 이 스크립트를 만든다. API 키 없이 가짜 어댑터로 돈다.

`scripts/watch_flow.py` — 새 파일

```py
"""노드가 하나 끝날 때마다 기록판(상태)에서 바뀐 칸을 출력한다. API 키 없이 가짜 어댑터로 돈다."""
import asyncio
import sys
from langgraph.checkpoint.memory import InMemorySaver

sys.path.append("tests")  # 가짜 어댑터(tests/fakes.py)를 빌려 쓴다
from fakes import FakeTranscriber, RecordingMailSender, ScriptedMailWriter
from voice_mail.domain.mail import MailFacts
from voice_mail.infrastructure.langgraph.nodes import VoiceMailNodes
from voice_mail.infrastructure.langgraph.workflow import build_workflow_graph
from voice_mail.infrastructure.memory.contact_repository import InMemoryContactRepository


async def main() -> None:
    facts = MailFacts("김민수", "minsu.kim@example.com", "회의 안건 요청", "12월 7일 오후 3시")
    nodes = VoiceMailNodes(
        transcriber=FakeTranscriber("김민수 님께 회의 안건을 12월 7일 오후 3시까지 요청해 줘"),
        writer=ScriptedMailWriter(facts, scores=[2, 3, 4]),  # 2점 → 보완 → 3점 → 보완 → 4점
        contacts=InMemoryContactRepository(),
        sender=RecordingMailSender(),
    )
    graph = build_workflow_graph(nodes).compile(checkpointer=InMemorySaver())
    config = {"configurable": {"thread_id": "watch-1"}}
    start = {"thread_id": "watch-1", "audio_path": "memo.wav", "iteration_count": 0}

    # stream_mode="updates": 노드가 끝날 때마다 {노드 이름: 그 노드가 돌려준 값}이 하나씩 나온다.
    step = 0
    async for chunk in graph.astream(start, config, stream_mode="updates"):
        for node_name, changed in chunk.items():
            step += 1
            print(f"\n[{step}] {node_name}")
            for key, value in changed.items():
                print(f"    {key} = {value!r}")


if __name__ == "__main__":
    asyncio.run(main())
```

```powershell
$env:PYTHONPATH = "src"; uv run python scripts/watch_flow.py
```

`[1] process_audio` → `[2] sync_contacts` → `critique_draft`(2점) → `refine_draft` → `critique_draft`(3점) → `refine_draft` → `critique_draft`(4점) → `[8] send_email` 순서로 8줄 묶음이 나온다.

- `stream_mode="updates"`는 노드가 **돌려준 값만** 보여 준다. 전체 상태가 아니다([LangGraph 스트리밍 문서](https://docs.langchain.com/oss/python/langgraph/streaming), 설치 소스 `langgraph/types.py`).
- 그래서 `review_history`가 매번 한 건씩만 보인다. 그 한 건을 리듀서(`operator.add`)가 기존 목록 뒤에 붙인다. 쌓인 전체를 보려면 끝난 뒤 `await graph.aget_state(config)`로 읽는다.

## 자주 막히는 곳

- **`2→3→3`에서 보완이 3번 일어난다.** 라우터 조건이 `iteration_count > 2`로 되어 있다. `>= MAX_REFINEMENTS`인지 본다.
- **`review_history`에 마지막 한 건만 남는다.** `Annotated[..., operator.add]`가 빠져 덮어쓰기가 됐다.
- **`aget_state`가 빈 값을 준다.** `compile(checkpointer=...)`를 빠뜨렸거나, 실행과 조회에 다른 `thread_id`를 썼다.
- **`ValueError: Checkpointer requires one or more of the following 'configurable' keys: thread_id, checkpoint_ns, checkpoint_id`.** 체크포인터를 붙인 그래프는 `ainvoke`에 `config`를 꼭 넘겨야 한다.
