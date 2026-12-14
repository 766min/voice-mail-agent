import io
import wave
import pytest
from fakes import FakeTranscriber, RecordingMailSender, ScriptedMailWriter
from fastapi import FastAPI
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver
from common.exception_handlers import register_exception_handlers
from voice_mail.application.service import VoiceMailApplicationService
from voice_mail.domain.errors import ModelUnavailable
from voice_mail.domain.mail import Contact, EmailAddress, MailFacts
from voice_mail.infrastructure.langgraph.engine import LangGraphVoiceMailEngine
from voice_mail.infrastructure.langgraph.nodes import VoiceMailNodes
from voice_mail.infrastructure.langgraph.workflow import build_workflow_graph
from voice_mail.infrastructure.memory.contact_repository import InMemoryContactRepository
from voice_mail.infrastructure.storage.local_audio_storage import LocalAudioStorage
from voice_mail.presentation.dependencies import provide_voice_mail_service
from voice_mail.presentation.error_handlers import register_voice_mail_error_handlers
from voice_mail.presentation.routers.v1.router import router

FACTS = MailFacts("김민지", None, "회의 안건 요청", "12월 7일 오후 3시")


def make_wav(seconds: float = 0.1) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x00" * int(16000 * seconds))
    return buf.getvalue()


class BrokenTranscriber:
    async def transcribe(self, audio_path: str) -> str:
        raise ModelUnavailable("모델 서버 응답 없음")


def make_client(tmp_path, transcriber=None) -> TestClient:
    contacts = InMemoryContactRepository([Contact("김민지", EmailAddress("minji@example.com"))])
    nodes = VoiceMailNodes(transcriber or FakeTranscriber("전사문"), ScriptedMailWriter(FACTS, [4]), contacts, RecordingMailSender())
    engine = LangGraphVoiceMailEngine(build_workflow_graph(nodes), checkpointer_factory=InMemorySaver)
    service = VoiceMailApplicationService(engine, LocalAudioStorage(str(tmp_path)))

    app = FastAPI()
    register_exception_handlers(app)
    register_voice_mail_error_handlers(app)
    app.dependency_overrides[provide_voice_mail_service] = lambda: service
    app.include_router(router)
    return TestClient(app)


def post(client, thread_id: str, data: bytes):
    return client.post("/v1/voice-mail/process", data={"thread_id": thread_id}, files={"audio": ("memo.wav", data, "audio/wav")})


def test_process_then_history(tmp_path):
    client = make_client(tmp_path)

    res = post(client, "t-api-1", make_wav())
    assert res.status_code == 200
    body = res.json()
    assert body["success"] is True
    assert body["data"]["status"] == "SENT"
    assert body["data"]["recipient_email"] == "minji@example.com"
    assert (tmp_path / "t-api-1.wav").exists()

    hist = client.get("/v1/voice-mail/t-api-1/history")
    assert hist.status_code == 200
    assert hist.json()["data"][0]["status"] == "SENT"   # 최신 것이 먼저


@pytest.mark.parametrize(
    ("thread_id", "data", "status", "code"),
    [
        ("bad/../id", make_wav(), 400, "INVALID_THREAD_ID"),
        ("t-big", b"RIFF\x00\x00\x00\x00WAVE" + b"\x00" * (5 * 1024 * 1024), 413, "AUDIO_TOO_LARGE"),
        ("t-mp3", b"ID3\x04\x00\x00\x00\x00\x00\x00\x00\x00", 415, "UNSUPPORTED_AUDIO"),
    ],
)
def test_upload_is_rejected(tmp_path, thread_id, data, status, code):
    res = post(make_client(tmp_path), thread_id, data)
    assert res.status_code == status
    assert res.json()["code"] == code


def test_duplicate_thread_and_missing_history(tmp_path):
    client = make_client(tmp_path)
    assert post(client, "t-dup", make_wav()).status_code == 200

    dup = post(client, "t-dup", make_wav())
    assert (dup.status_code, dup.json()["code"]) == (409, "DUPLICATE_THREAD")

    missing = client.get("/v1/voice-mail/never-ran/history")
    assert (missing.status_code, missing.json()["code"]) == (404, "THREAD_NOT_FOUND")


def test_model_failure_is_502(tmp_path):
    res = post(make_client(tmp_path, transcriber=BrokenTranscriber()), "t-502", make_wav())
    assert (res.status_code, res.json()["code"]) == (502, "MODEL_UNAVAILABLE")


def test_missing_field_is_422(tmp_path):
    res = make_client(tmp_path).post("/v1/voice-mail/process", data={"thread_id": "t-x"})
    assert (res.status_code, res.json()["code"]) == (422, "REQUEST_VALIDATION_ERROR")
