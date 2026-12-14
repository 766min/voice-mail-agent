import pytest
from fakes import FakeTranscriber, RecordingMailSender, ScriptedMailWriter
from langgraph.checkpoint.memory import InMemorySaver
from voice_mail.domain.mail import Contact, EmailAddress, MailFacts
from voice_mail.infrastructure.langgraph.nodes import VoiceMailNodes
from voice_mail.infrastructure.langgraph.workflow import build_workflow_graph
from voice_mail.infrastructure.memory.contact_repository import InMemoryContactRepository

FACTS = MailFacts(recipient_name="김민지", recipient_email=None, purpose="회의 안건 요청", deadline="12월 7일 오후 3시")

def build(scores: list[int], facts: MailFacts = FACTS, contacts: list[Contact] | None = None):
    repo = InMemoryContactRepository(contacts if contacts is not None else [Contact("김민지", EmailAddress("minji@example.com"))])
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
    facts = MailFacts("몬치치", "mcc@example.com", "견적서 요청", None)
    graph, sender, repo = build([4], facts=facts, contacts=[])

    result = await graph.ainvoke(start("t-new"), config("t-new"))

    assert result["contact_action"] == "CREATED"
    assert [c.email.value for c in await repo.find_by_name("몬치치")] == ["mcc@example.com"]
    assert sender.sent[0]["to"] == "mcc@example.com"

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
