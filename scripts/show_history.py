"""다른 프로세스에서 thread_id 하나의 실행 이력을 DB에서 읽는다. 재시작해도 남아 있는지 확인하는 용도."""
import asyncio
import sys
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from common.config import get_settings
from common.database import DatabaseManager
from common.logger import setup_logging
from voice_mail.infrastructure.langgraph.nodes import VoiceMailNodes
from voice_mail.infrastructure.langgraph.workflow import build_workflow_graph

db_manager = DatabaseManager(get_settings())


async def main(thread_id: str) -> None:
    await db_manager.initialize()
    try:
        # 이력만 읽으므로 노드에 넣을 어댑터는 필요 없다.
        graph = build_workflow_graph(VoiceMailNodes(None, None, None, None)).compile(
            checkpointer=AsyncPostgresSaver(db_manager.pool)
        )
        config = {"configurable": {"thread_id": thread_id}}
        async for snapshot in graph.aget_state_history(config):  # 최신 것부터 나온다
            step = snapshot.metadata.get("step")
            print(f"step={step:>2} next={snapshot.next} status={snapshot.values.get('status')} score={snapshot.values.get('quality_score')}")
    finally:
        await db_manager.close()


if __name__ == "__main__":
    setup_logging(get_settings().logging_mode)
    asyncio.run(main(sys.argv[1]), loop_factory=asyncio.SelectorEventLoop)
