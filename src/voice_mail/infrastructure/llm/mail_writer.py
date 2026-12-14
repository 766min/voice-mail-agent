from langchain_core.language_models import BaseChatModel
from voice_mail.domain.errors import ModelUnavailable
from voice_mail.domain.mail import DraftReview, EmailDraft, MailFacts
from voice_mail.infrastructure.llm.prompts import CRITIQUE_SYSTEM, EXTRACT_SYSTEM, REFINE_SYSTEM
from voice_mail.infrastructure.llm.schemas import ExtractedMail, ReviewResult, RevisedDraft


def _facts_xml(facts: MailFacts) -> str:
    return (
        "<facts>\n"
        f"받는 사람: {facts.recipient_name or '없음'}\n"
        f"목적: {facts.purpose}\n"
        f"마감: {facts.deadline or '없음'}\n"
        "</facts>"
    )


def _draft_xml(draft: EmailDraft) -> str:
    return f"<draft>\n제목: {draft.subject}\n본문:\n{draft.body}\n</draft>"


def _blank_to_none(value: str | None) -> str | None:
    # 모델이 null 대신 문자열 "null"이나 빈 문자열을 줄 때가 있다(12단계 평가에서 발견). 없는 값으로 본다.
    if value is None or value.strip().lower() in {"", "null", "none"}:
        return None
    return value.strip()


async def _ask(runnable, messages):
    try:
        return await runnable.ainvoke(messages)
    except Exception as exc:  # 네트워크 오류, 한도 초과, 구조화 출력 검증 실패를 한 가지로 묶는다
        raise ModelUnavailable(f"텍스트 모델 호출 실패: {exc!r}") from exc


class LlmMailWriter:
    """MailWriter 포트의 구현. Pydantic 응답을 도메인 값 객체로 바꿔서 돌려준다."""

    def __init__(self, llm: BaseChatModel, extract_system: str = EXTRACT_SYSTEM):
        # extract_system: 12단계 평가에서 프롬프트 버전을 바꿔 끼우려고 받는다. 앱은 기본값을 쓴다.
        self._extract_system = extract_system
        self._extractor = llm.with_structured_output(ExtractedMail)
        self._critic = llm.with_structured_output(ReviewResult)
        self._reviser = llm.with_structured_output(RevisedDraft)

    async def extract(self, transcript: str) -> tuple[MailFacts, EmailDraft]:
        result: ExtractedMail = await _ask(self._extractor, [
            ("system", self._extract_system),
            ("human", f"<memo>\n{transcript}\n</memo>"),
        ])
        facts = MailFacts(
            _blank_to_none(result.recipient_name),
            _blank_to_none(result.recipient_email),
            result.purpose,
            _blank_to_none(result.deadline),
        )
        return facts, EmailDraft(result.subject, result.body)

    async def critique(self, facts: MailFacts, draft: EmailDraft) -> DraftReview:
        result: ReviewResult = await _ask(self._critic, [
            ("system", CRITIQUE_SYSTEM),
            ("human", f"{_facts_xml(facts)}\n{_draft_xml(draft)}"),
        ])
        return DraftReview(result.score, result.feedback)

    async def refine(self, facts: MailFacts, draft: EmailDraft, review: DraftReview) -> EmailDraft:
        result: RevisedDraft = await _ask(self._reviser, [
            ("system", REFINE_SYSTEM),
            ("human", f"{_facts_xml(facts)}\n{_draft_xml(draft)}\n<feedback>\n{review.feedback}\n</feedback>"),
        ])
        return EmailDraft(result.subject, result.body)
