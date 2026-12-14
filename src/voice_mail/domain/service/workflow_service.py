from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Protocol, runtime_checkable
from voice_mail.domain.approval import ApprovalDecision


@dataclass(frozen=True)
class MailResult:
    """그래프 실행 결과를 응용 서비스에 넘기는 값. LangGraph 상태를 그대로 노출하지 않는다."""
    thread_id: str
    status: str | None
    transcript: str | None
    recipient_name: str | None
    recipient_email: str | None
    contact_action: str | None
    subject: str | None
    body: str | None
    quality_score: int | None
    quality_passed: bool | None
    iteration_count: int
    approval_token: str | None = None   # 승인 대기 중일 때만 값이 있다. 응답에는 링크로만 나간다.
    contact_candidates: tuple[str, ...] = ()   # 동명이인으로 멈췄을 때 고를 수 있는 이메일


@dataclass(frozen=True)
class HistoryEntry:
    step: int
    next_nodes: tuple[str, ...]
    status: str | None
    quality_score: int | None
    created_at: str | None


@dataclass(frozen=True)
class ProgressEvent:
    """노드 하나가 끝났다는 알림. 화면에 보여 줄 값만 담는다(전사문·토큰은 넣지 않는다)."""
    node: str
    status: str | None
    quality_score: int | None
    iteration_count: int | None


@runtime_checkable
class VoiceMailWorkflow(Protocol):
    """워크플로 엔진 포트. 응용 서비스는 LangGraph를 모르고 이 약속만 안다."""

    async def exists(self, thread_id: str) -> bool: ...

    async def run(self, thread_id: str, audio_path: str) -> MailResult: ...

    def stream(self, thread_id: str, audio_path: str) -> AsyncIterator[ProgressEvent]:
        """run과 같은 실행이지만 노드가 끝날 때마다 ProgressEvent를 내보낸다."""
        ...

    async def history(self, thread_id: str) -> list[HistoryEntry]: ...

    async def latest(self, thread_id: str) -> MailResult | None: ...

    async def pending_approval(self, thread_id: str) -> MailResult | None:
        """승인 대기로 멈춰 있으면 그 시점 결과, 아니면 None"""
        ...

    async def resume_approval(self, thread_id: str, decision: ApprovalDecision) -> MailResult: ...

    async def pending_choice(self, thread_id: str) -> MailResult | None:
        """동명이인 선택 대기로 멈춰 있으면 그 시점 결과, 아니면 None"""
        ...

    async def resume_choice(self, thread_id: str, email: str) -> MailResult: ...
