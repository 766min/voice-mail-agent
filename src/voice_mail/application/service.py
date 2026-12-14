import secrets
from collections.abc import AsyncIterator
from voice_mail.domain.approval import ApprovalDecision
from voice_mail.domain.audio import check_thread_id, check_wav
from voice_mail.domain.errors import (
    DuplicateThread,
    InvalidApprovalToken,
    InvalidContactChoice,
    NotPendingApproval,
    NotPendingChoice,
    ThreadNotFound,
)
from voice_mail.domain.mail import EmailAddress
from voice_mail.domain.service.ports import AudioStorage
from voice_mail.domain.service.workflow_service import HistoryEntry, MailResult, ProgressEvent, VoiceMailWorkflow


class VoiceMailApplicationService:
    """유스케이스 순서만 안다: 검사 → 저장 → 그래프 실행. FastAPI도 LangGraph도 모른다."""

    def __init__(self, workflow: VoiceMailWorkflow, storage: AudioStorage):
        self._workflow = workflow
        self._storage = storage

    async def _accept(self, thread_id: str, audio: bytes) -> str:
        """검사 → 중복 확인 → 저장. 처리 방식(한 번에 / 스트리밍)과 관계없이 같다."""
        check_thread_id(thread_id)
        check_wav(audio)
        if await self._workflow.exists(thread_id):
            raise DuplicateThread(f"이미 사용한 thread_id입니다: {thread_id}")
        return await self._storage.save(thread_id, audio)

    async def process(self, thread_id: str, audio: bytes) -> MailResult:
        path = await self._accept(thread_id, audio)
        return await self._workflow.run(thread_id, path)

    async def process_stream(self, thread_id: str, audio: bytes) -> AsyncIterator[ProgressEvent]:
        path = await self._accept(thread_id, audio)
        async for event in self._workflow.stream(thread_id, path):
            yield event

    async def result(self, thread_id: str) -> MailResult:
        check_thread_id(thread_id)
        latest = await self._workflow.latest(thread_id)
        if latest is None:
            raise ThreadNotFound(f"실행 이력이 없습니다: {thread_id}")
        return latest

    async def approval(self, thread_id: str, token: str) -> MailResult:
        """승인 링크 확인. 승인 대기 중이고 토큰이 맞을 때만 초안을 돌려준다."""
        check_thread_id(thread_id)
        pending = await self._workflow.pending_approval(thread_id)
        if pending is None:
            if not await self._workflow.exists(thread_id):
                raise ThreadNotFound(f"실행 이력이 없습니다: {thread_id}")
            raise NotPendingApproval(f"승인 대기 중인 메일이 아닙니다: {thread_id}")
        # 비교 시간이 같은 글자 수에 따라 달라지지 않게 compare_digest를 쓴다. 바이트로 바꿔 비ASCII 입력도 받는다.
        if not secrets.compare_digest(token.encode(), (pending.approval_token or "").encode()):
            raise InvalidApprovalToken("승인 링크가 올바르지 않습니다.")
        return pending

    async def decide(self, thread_id: str, token: str, decision: ApprovalDecision) -> MailResult:
        # shortcut: 같은 링크로 동시에 두 번 누르면 둘 다 확인을 통과할 수 있다, 실서비스면 thread_id 단위 잠금 추가
        await self.approval(thread_id, token)
        return await self._workflow.resume_approval(thread_id, decision)

    async def choose_contact(self, thread_id: str, email: str) -> MailResult:
        """동명이인 중 한 명을 고르고 재개한다. 발송 여부는 뒤의 승인 단계가 다시 막는다."""
        check_thread_id(thread_id)
        pending = await self._workflow.pending_choice(thread_id)
        if pending is None:
            if not await self._workflow.exists(thread_id):
                raise ThreadNotFound(f"실행 이력이 없습니다: {thread_id}")
            raise NotPendingChoice(f"수신자 선택을 기다리는 메일이 아닙니다: {thread_id}")
        chosen = EmailAddress(email).value   # 형식이 틀리면 DomainError(422)
        if chosen not in pending.contact_candidates:
            raise InvalidContactChoice(f"후보에 없는 주소입니다: {email}")
        return await self._workflow.resume_choice(thread_id, chosen)

    async def history(self, thread_id: str) -> list[HistoryEntry]:
        check_thread_id(thread_id)
        entries = await self._workflow.history(thread_id)
        if not entries:
            raise ThreadNotFound(f"실행 이력이 없습니다: {thread_id}")
        return entries
