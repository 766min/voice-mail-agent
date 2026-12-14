import pytest
from fakes import FakeTranscriber, RecordingMailSender, ScriptedMailWriter
from voice_mail.domain.mail import Contact, DomainError, DraftReview, EmailAddress, MailFacts
from voice_mail.infrastructure.langgraph.nodes import VoiceMailNodes
from voice_mail.infrastructure.langgraph.workflow import build_workflow_graph
from voice_mail.infrastructure.memory.contact_repository import InMemoryContactRepository

FACTS = MailFacts(recipient_name="김민지", recipient_email=None, purpose="회의 안건 요청", deadline="12월 7일 오후 3시")

def initial_state(thread_id: str) -> dict:
    return {"thread_id": thread_id, "audio_path": "sample.wav", "iteration_count": 0}

def test_value_objects_reject_invalid_values():
    with pytest.raises(DomainError):
        EmailAddress("not-an-email")
    with pytest.raises(DomainError):
        DraftReview(6, "범위 밖")
    assert EmailAddress(" Minji@Example.com ").value == "minji@example.com"

async def test_fixed_run_sends_once_with_score_4():
    contacts = InMemoryContactRepository([Contact("김민지", EmailAddress("minji@example.com"))])
    sender = RecordingMailSender()
    nodes = VoiceMailNodes(FakeTranscriber("김민지 님께 ..."), ScriptedMailWriter(FACTS, [4]), contacts, sender)
    graph = build_workflow_graph(nodes).compile()

    result = await graph.ainvoke(initial_state("t-1"))

    assert result["recipient_email"] == "minji@example.com"
    assert result["contact_action"] == "MATCHED"
    assert result["deadline"] == "12월 7일 오후 3시"
    assert result["quality_score"] == 4
    assert result["iteration_count"] == 0
    assert result["quality_passed"] is True
    assert result["status"] == "SENT"
    assert len(sender.sent) == 1
