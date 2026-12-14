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
    facts = MailFacts("김민지", "minji.kim@example.com", "회의 안건 요청", "12월 7일 오후 3시")
    nodes = VoiceMailNodes(
        transcriber=FakeTranscriber("김민지 님께 회의 안건을 12월 7일 오후 3시까지 요청해 줘"),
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
