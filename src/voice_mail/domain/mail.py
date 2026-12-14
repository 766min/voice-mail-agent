import re
from dataclasses import dataclass
from voice_mail.domain.enums import ContactAction

EMAIL_PATTERN = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
PASSING_SCORE = 4      # 이 점수 이상이면 검수 통과
MAX_REFINEMENTS = 2    # 보완은 최대 2회

class DomainError(ValueError):
    """도메인 규칙 위반"""

@dataclass(frozen=True)
class EmailAddress:
    """형식이 올바른 이메일만 만들어지는 값 객체"""
    value: str

    def __post_init__(self):
        normalized = self.value.strip().lower()
        if not EMAIL_PATTERN.match(normalized):
            raise DomainError(f"유효하지 않은 이메일 주소: {self.value}")
        # frozen dataclass라 일반 대입이 막혀 있어 object.__setattr__로 정규화 값을 넣는다.
        object.__setattr__(self, "value", normalized)

@dataclass(frozen=True)
class Contact:
    name: str
    email: EmailAddress

@dataclass(frozen=True)
class MailFacts:
    """음성 메모에서 뽑은 사실. 보완 루프가 바꾸면 안 되는 값들이다."""
    recipient_name: str | None
    recipient_email: str | None
    purpose: str
    deadline: str | None

@dataclass(frozen=True)
class EmailDraft:
    subject: str
    body: str

    def __post_init__(self):
        if not self.subject.strip() or not self.body.strip():
            raise DomainError("메일 제목과 본문은 비어 있을 수 없다")

@dataclass(frozen=True)
class DraftReview:
    score: int
    feedback: str

    def __post_init__(self):
        if not isinstance(self.score, int) or not 1 <= self.score <= 5:
            raise DomainError(f"검수 점수는 1~5 정수여야 한다: {self.score}")

    @property
    def passes(self) -> bool:
        return self.score >= PASSING_SCORE

@dataclass(frozen=True)
class ContactDecision:
    action: ContactAction
    contact: Contact | None

def decide_contact(name: str | None, spoken_email: str | None, matches: list[Contact]) -> ContactDecision:
    """주소록 검색 결과와 음성에 나온 이메일로 수신자를 정한다. (DB를 모르는 순수 함수)"""
    if not name:
        return ContactDecision(ContactAction.UNRESOLVED, None)

    if spoken_email:
        email = EmailAddress(spoken_email)
        if any(c.email == email for c in matches):
            return ContactDecision(ContactAction.MATCHED, Contact(name, email))
        if len(matches) == 1:
            return ContactDecision(ContactAction.UPDATED, Contact(name, email))
        return ContactDecision(ContactAction.CREATED, Contact(name, email))

    if len(matches) == 1:
        return ContactDecision(ContactAction.MATCHED, matches[0])
    if len(matches) >= 2:
        return ContactDecision(ContactAction.AMBIGUOUS, None)   # 누구인지는 사람이 고른다
    return ContactDecision(ContactAction.UNRESOLVED, None)
