from typing import Protocol, runtime_checkable
from voice_mail.domain.mail import Contact, DraftReview, EmailAddress, EmailDraft, MailFacts

@runtime_checkable
class AudioTranscriber(Protocol):
    """음성 파일을 한국어 전사문으로 바꾸는 포트"""
    async def transcribe(self, audio_path: str) -> str: ...

@runtime_checkable
class MailWriter(Protocol):
    """전사문에서 사실을 뽑고, 초안을 쓰고, 검수·보완하는 포트"""
    async def extract(self, transcript: str) -> tuple[MailFacts, EmailDraft]: ...

    async def critique(self, facts: MailFacts, draft: EmailDraft) -> DraftReview: ...

    async def refine(self, facts: MailFacts, draft: EmailDraft, review: DraftReview) -> EmailDraft: ...

@runtime_checkable
class ContactRepository(Protocol):
    """주소록 저장소 포트"""
    async def find_by_name(self, name: str) -> list[Contact]: ...

    async def add(self, contact: Contact) -> None: ...

    async def change_email(self, name: str, email: EmailAddress) -> None: ...

@runtime_checkable
class MailSender(Protocol):
    """메일 발송 포트. 7단계부터 MCP send_email 도구가 구현한다."""
    async def send(self, thread_id: str, to: str, subject: str, body: str) -> str: ...

@runtime_checkable
class AudioStorage(Protocol):
    """업로드한 음성을 저장하고 그래프가 읽을 경로를 돌려주는 포트"""
    async def save(self, thread_id: str, data: bytes) -> str: ...
