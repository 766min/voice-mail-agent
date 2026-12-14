from voice_mail.domain.mail import DraftReview, EmailDraft, MailFacts
from voice_mail.domain.rules import apply_rules, check_rules
from voice_mail.domain.service.ports import MailWriter


class RuleCheckedMailWriter:
    """MailWriter를 감싸서 검수 결과에 코드 규칙을 덧씌우는 데코레이터.

    추출·보완은 안쪽 작성기에 그대로 맡기고, critique만 LLM 점수 → 규칙 순서로 거친다.
    노드와 그래프는 MailWriter 포트만 알기 때문에 바뀌지 않는다.
    """

    def __init__(self, inner: MailWriter):
        self._inner = inner

    async def extract(self, transcript: str) -> tuple[MailFacts, EmailDraft]:
        return await self._inner.extract(transcript)

    async def critique(self, facts: MailFacts, draft: EmailDraft) -> DraftReview:
        review = await self._inner.critique(facts, draft)
        return apply_rules(review, check_rules(facts, draft))

    async def refine(self, facts: MailFacts, draft: EmailDraft, review: DraftReview) -> EmailDraft:
        return await self._inner.refine(facts, draft, review)
