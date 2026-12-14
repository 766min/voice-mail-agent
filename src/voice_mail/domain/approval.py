from dataclasses import dataclass
from voice_mail.domain.enums import ApprovalAction
from voice_mail.domain.mail import EmailAddress, EmailDraft


@dataclass(frozen=True)
class ApprovalDecision:
    """승인자의 결정. 수정(EDIT)이면 고친 제목·본문이 비어 있지 않아야 만들어진다."""
    action: ApprovalAction
    subject: str | None = None
    body: str | None = None
    recipient_email: str | None = None   # 수정할 때만, 비우면 원래 주소 유지

    def __post_init__(self):
        if self.action != ApprovalAction.EDIT:
            return
        EmailDraft(self.subject or "", self.body or "")   # 비어 있으면 DomainError
        if self.recipient_email:
            object.__setattr__(self, "recipient_email", EmailAddress(self.recipient_email).value)
