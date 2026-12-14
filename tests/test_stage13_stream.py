from fakes import FakeTranscriber, RecordingMailSender, ScriptedMailWriter
from fastapi import FastAPI
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver
from test_stage5_api import FACTS, BrokenTranscriber, make_wav
from voice_mail.application.service import VoiceMailApplicationService
from voice_mail.domain.mail import Contact, EmailAddress
from voice_mail.infrastructure.langgraph.engine import LangGraphVoiceMailEngine
from voice_mail.infrastructure.langgraph.nodes import VoiceMailNodes
from voice_mail.infrastructure.langgraph.workflow import build_workflow_graph
from voice_mail.infrastructure.memory.contact_repository import InMemoryContactRepository
from voice_mail.infrastructure.storage.local_audio_storage import LocalAudioStorage
from voice_mail.presentation.dependencies import provide_voice_mail_service
from voice_mail.presentation.routers.web import router as web_router
from voice_mail.presentation.routers.ws import router as ws_router


def make_client(tmp_path, scores=(2, 4), transcriber=None) -> TestClient:
    contacts = InMemoryContactRepository([Contact("김민지", EmailAddress("minji@example.com"))])
    nodes = VoiceMailNodes(transcriber or FakeTranscriber("전사문"), ScriptedMailWriter(FACTS, list(scores)), contacts, RecordingMailSender())
    engine = LangGraphVoiceMailEngine(build_workflow_graph(nodes, require_approval=True), checkpointer_factory=InMemorySaver)
    service = VoiceMailApplicationService(engine, LocalAudioStorage(str(tmp_path)))
    app = FastAPI()
    app.dependency_overrides[provide_voice_mail_service] = lambda: service
    app.include_router(web_router)   # approval_url이 승인 화면 이름으로 주소를 만든다
    app.include_router(ws_router)
    return TestClient(app)


def collect(client, thread_id: str, data: bytes) -> list[dict]:
    messages = []
    with client.websocket_connect(f"/ws/voice-mail/{thread_id}") as ws:
        ws.send_bytes(data)
        while True:
            message = ws.receive_json()
            messages.append(message)
            if message["type"] in ("done", "error"):
                return messages


def test_progress_then_done(tmp_path):
    messages = collect(make_client(tmp_path), "ws-1", make_wav())

    nodes = [m["node"] for m in messages if m["type"] == "progress"]
    # 점수 2 → 보완 → 4 → 승인 준비. 승인 대기에서 멈추므로 send_email은 오지 않는다.
    assert nodes == ["process_audio", "sync_contacts", "critique_draft", "refine_draft", "critique_draft", "prepare_approval"]
    scores = [m["quality_score"] for m in messages if m.get("node") == "critique_draft"]
    assert scores == [2, 4]

    done = messages[-1]
    assert done["type"] == "done"
    assert done["result"]["status"] == "PENDING_APPROVAL"
    assert done["result"]["approval_url"].startswith("http://testserver/voice-mail/ws-1/approve?token=")
    assert "approval_token" not in done["result"]
    assert all("transcript" not in m for m in messages if m["type"] == "progress")


def test_bad_audio_sends_error(tmp_path):
    messages = collect(make_client(tmp_path), "ws-2", b"not a wav file")
    assert messages == [{"type": "error", "code": "UNSUPPORTED_AUDIO", "message": "WAV 파일만 받습니다."}]


def test_model_failure_mid_stream_sends_error(tmp_path):
    messages = collect(make_client(tmp_path, transcriber=BrokenTranscriber()), "ws-3", make_wav())
    assert messages[-1]["type"] == "error"
    assert messages[-1]["code"] == "MODEL_UNAVAILABLE"
