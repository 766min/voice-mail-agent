from fakes import FakeTranscriber, RecordingMailSender, ScriptedMailWriter
from langchain_core.callbacks import BaseCallbackHandler
from langgraph.checkpoint.memory import InMemorySaver
from voice_mail.domain.mail import Contact, EmailAddress, MailFacts
from voice_mail.infrastructure.langgraph.engine import LangGraphVoiceMailEngine
from voice_mail.infrastructure.langgraph.nodes import VoiceMailNodes
from voice_mail.infrastructure.langgraph.workflow import build_workflow_graph
from voice_mail.infrastructure.memory.contact_repository import InMemoryContactRepository


class RecordingTracer(BaseCallbackHandler):
    """Langfuse CallbackHandler 대신 끼워서, 그래프가 넘겨주는 실행 정보를 기록한다."""

    def __init__(self):
        self.chains: list[tuple[str | None, dict, list]] = []

    def on_chain_start(self, serialized, inputs, *, metadata=None, tags=None, name=None, **kwargs):
        self.chains.append((name or kwargs.get("run_name"), metadata or {}, tags or []))


def make_engine(callbacks_factory):
    contacts = InMemoryContactRepository([Contact("김민지", EmailAddress("minji@example.com"))])
    facts = MailFacts("김민지", None, "회의 안건 요청", "12월 7일 오후 3시")
    nodes = VoiceMailNodes(FakeTranscriber("전사문"), ScriptedMailWriter(facts, [4]), contacts, RecordingMailSender())
    return LangGraphVoiceMailEngine(build_workflow_graph(nodes), InMemorySaver, callbacks_factory)


async def test_run_attaches_tracer_with_session_and_tags():
    tracers: list[RecordingTracer] = []

    def factory():
        tracers.append(RecordingTracer())
        return [tracers[-1]]

    engine = make_engine(factory)
    await engine.run("trace-1", "memo.wav")
    await engine.history("trace-1")   # 조회는 추적하지 않는다

    assert len(tracers) == 1          # 실행 한 번에 핸들러 하나
    names = [name for name, _, _ in tracers[0].chains]
    assert {"process_audio", "sync_contacts", "critique_draft", "send_email"} <= set(names)
    _, metadata, _ = tracers[0].chains[0]
    assert metadata["langfuse_session_id"] == "trace-1"
    assert metadata["langfuse_tags"] == ["voice-mail", "process"]


async def test_no_tracer_still_runs():
    engine = make_engine(lambda: [])   # Langfuse 키가 없을 때 get_langfuse_callback()이 돌려주는 값
    result = await engine.run("trace-2", "memo.wav")
    assert result.status == "SENT"
