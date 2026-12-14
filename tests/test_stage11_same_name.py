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

TWO_MINJI = [
    Contact("김민지", EmailAddress("minji@example.com")),
    Contact("김민지", EmailAddress("minji.kim@sales.example.com")),
]


def test_two_matches_without_spoken_email_is_ambiguous():
    assert decide_contact("김민지", None, TWO_MINJI).action == ContactAction.AMBIGUOUS
    # 음성에 이메일이 있고 그중 한 명과 같으면 묻지 않는다
    assert decide_contact("김민지", "minji@example.com", TWO_MINJI).action == ContactAction.MATCHED


@pytest.fixture
def ctx(tmp_path):
    sender = RecordingMailSender()
    nodes = VoiceMailNodes(FakeTranscriber("전사문"), ScriptedMailWriter(FACTS, [4]), InMemoryContactRepository(TWO_MINJI), sender)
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
    assert data["contact_candidates"] == ["minji@example.com", "minji.kim@sales.example.com"]
    assert data["approval_url"] is None
    assert sender.sent == []

    page = client.get("/voice-mail/same-1")
    assert "김민지 님이 여러 명입니다" in page.text
    assert 'value="minji.kim@sales.example.com"' in page.text


def test_choice_resumes_into_approval_then_send(ctx):
    client, sender = ctx
    process(client, "same-2")

    bad = client.post("/v1/voice-mail/same-2/contact-choice", json={"email": "other@example.com"})
    assert bad.status_code == 400
    assert bad.json()["code"] == "INVALID_CONTACT_CHOICE"

    chosen = client.post("/v1/voice-mail/same-2/contact-choice", json={"email": "Minji.Kim@Sales.example.com"}).json()["data"]
    assert chosen["status"] == "PENDING_APPROVAL"          # 고른 뒤 검수 → 승인 대기
    assert chosen["recipient_email"] == "minji.kim@sales.example.com"
    assert chosen["contact_action"] == "MATCHED"
    assert sender.sent == []

    again = client.post("/v1/voice-mail/same-2/contact-choice", json={"email": "minji@example.com"})
    assert again.status_code == 409

    token = parse_qs(urlparse(chosen["approval_url"]).query)["token"][0]
    sent = client.post("/v1/voice-mail/same-2/approval", json={"token": token, "decision": "approve"}).json()["data"]
    assert sent["status"] == "SENT"
    assert sender.sent[0]["to"] == "minji.kim@sales.example.com"


def test_web_choice_redirects(ctx):
    client, _ = ctx
    process(client, "same-3")

    res = client.post("/voice-mail/same-3/contact-choice", data={"email": "minji@example.com"}, follow_redirects=False)
    assert res.status_code == 303
    assert "PENDING_APPROVAL" in client.get("/voice-mail/same-3").text
