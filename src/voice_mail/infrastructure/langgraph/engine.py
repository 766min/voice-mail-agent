from collections.abc import AsyncIterator, Callable
from dataclasses import asdict
from langchain_core.callbacks import BaseCallbackHandler
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import StateGraph
from langgraph.types import Command
from voice_mail.domain.approval import ApprovalDecision
from voice_mail.domain.service.workflow_service import HistoryEntry, MailResult, ProgressEvent


def to_result(thread_id: str, values: dict) -> MailResult:
    return MailResult(
        thread_id=thread_id,
        status=values.get("status"),
        transcript=values.get("transcript"),
        recipient_name=values.get("recipient_name"),
        recipient_email=values.get("recipient_email"),
        contact_action=values.get("contact_action"),
        subject=values.get("subject"),
        body=values.get("body"),
        quality_score=values.get("quality_score"),
        quality_passed=values.get("quality_passed"),
        iteration_count=values.get("iteration_count", 0),
        approval_token=values.get("approval_token") or None,
        contact_candidates=tuple(values.get("contact_candidates") or ()),
    )


class LangGraphVoiceMailEngine:
    """VoiceMailWorkflow 포트의 LangGraph 구현.

    풀은 앱이 시작된 뒤(lifespan)에 열리므로, 체크포인터와 compile은 처음 쓸 때 한 번만 한다.
    callbacks_factory를 주면 그래프를 실행할 때마다 추적 콜백(Langfuse 등) 목록을 새로 받아 붙인다.
    """

    def __init__(
        self,
        builder: StateGraph,
        checkpointer_factory: Callable[[], BaseCheckpointSaver],
        callbacks_factory: Callable[[], list[BaseCallbackHandler]] | None = None,
    ):
        self._builder = builder
        self._checkpointer_factory = checkpointer_factory
        self._callbacks_factory = callbacks_factory
        self._app = None

    def _graph(self):
        if self._app is None:
            self._app = self._builder.compile(checkpointer=self._checkpointer_factory())
        return self._app

    @staticmethod
    def _config(thread_id: str) -> dict:
        return {"configurable": {"thread_id": thread_id}}

    def _run_config(self, thread_id: str, tags: list[str]) -> dict:
        """실행용 config. 조회(aget_state)에는 추적이 필요 없어 _config를 그대로 쓴다."""
        config = self._config(thread_id)
        callbacks = self._callbacks_factory() if self._callbacks_factory else []
        if callbacks:   # 추적이 꺼져 있으면 빈 목록이 온다
            config["callbacks"] = callbacks
            # CallbackHandler가 읽는 약속된 키. 같은 thread_id의 실행들이 한 세션으로 묶인다.
            config["metadata"] = {"langfuse_session_id": thread_id, "langfuse_tags": tags}
        return config

    async def exists(self, thread_id: str) -> bool:
        snapshot = await self._graph().aget_state(self._config(thread_id))
        return snapshot.created_at is not None  # 저장된 체크포인트가 없으면 None

    async def run(self, thread_id: str, audio_path: str) -> MailResult:
        start = {"thread_id": thread_id, "audio_path": audio_path, "iteration_count": 0}
        values = await self._graph().ainvoke(start, self._run_config(thread_id, ["voice-mail", "process"]))
        return to_result(thread_id, values)

    async def stream(self, thread_id: str, audio_path: str) -> AsyncIterator[ProgressEvent]:
        start = {"thread_id": thread_id, "audio_path": audio_path, "iteration_count": 0}
        config = self._run_config(thread_id, ["voice-mail", "stream"])
        # updates 모드: 노드가 끝날 때마다 {노드 이름: 그 노드가 돌려준 값}이 하나씩 온다.
        async for chunk in self._graph().astream(start, config, stream_mode="updates"):
            for node, update in chunk.items():
                if node.startswith("__"):   # "__interrupt__": 승인·선택 대기로 멈춤. 최종 결과로 따로 알린다
                    continue
                update = update or {}       # 아무것도 안 바꾼 노드는 None이 올 수 있다
                yield ProgressEvent(node, update.get("status"), update.get("quality_score"), update.get("iteration_count"))

    async def latest(self, thread_id: str) -> MailResult | None:
        snapshot = await self._graph().aget_state(self._config(thread_id))
        if snapshot.created_at is None:
            return None
        return to_result(thread_id, snapshot.values)

    async def _paused_at(self, thread_id: str, node: str) -> MailResult | None:
        snapshot = await self._graph().aget_state(self._config(thread_id))
        # 멈춘 그래프의 snapshot.next에는 다음에 실행할(=멈춘) 노드 이름이 들어 있다.
        if node not in snapshot.next:
            return None
        return to_result(thread_id, snapshot.values)

    async def pending_approval(self, thread_id: str) -> MailResult | None:
        return await self._paused_at(thread_id, "await_approval")

    async def pending_choice(self, thread_id: str) -> MailResult | None:
        return await self._paused_at(thread_id, "choose_contact")

    async def resume_choice(self, thread_id: str, email: str) -> MailResult:
        config = self._run_config(thread_id, ["voice-mail", "contact-choice"])
        values = await self._graph().ainvoke(Command(resume={"email": email}), config)
        return to_result(thread_id, values)

    async def resume_approval(self, thread_id: str, decision: ApprovalDecision) -> MailResult:
        # 재개 값은 체크포인트에 저장되므로 기본 타입 dict로 바꿔 넘긴다.
        resume = {**asdict(decision), "action": decision.action.value}
        values = await self._graph().ainvoke(Command(resume=resume), self._run_config(thread_id, ["voice-mail", "approval"]))
        return to_result(thread_id, values)

    async def history(self, thread_id: str) -> list[HistoryEntry]:
        return [
            HistoryEntry(
                step=s.metadata.get("step", -1),
                next_nodes=tuple(s.next),
                status=s.values.get("status"),
                quality_score=s.values.get("quality_score"),
                created_at=s.created_at,
            )
            async for s in self._graph().aget_state_history(self._config(thread_id))
        ]
