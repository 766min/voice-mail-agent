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
    contacts = InMemoryContactRepository([Contact("김민지", EmailAddress("minji@example.com"))])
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

    res = decide(client, "ap-3", token, "edit", subject="고친 제목", body="고친 본문", recipient_email="MINJI.KIM@example.com")
    assert res.json()["data"]["status"] == "SENT"
    assert sender.sent[0]["to"] == "minji.kim@example.com"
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
