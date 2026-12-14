"""LLM 검수와 따로 도는 코드 규칙. 같은 초안이면 언제나 같은 결과가 나온다."""
from voice_mail.domain.mail import DraftReview, EmailDraft, MailFacts

RULE_CAP_SCORE = 3   # 규칙을 하나라도 어기면 LLM 점수와 관계없이 이 점수를 넘지 못한다 (합격선 4 미만)


def _squash(text: str) -> str:
    return "".join(text.split())


def check_rules(facts: MailFacts, draft: EmailDraft) -> list[str]:
    """어긴 규칙을 사람이 읽을 문장으로 돌려준다. 빈 리스트면 통과."""
    problems = []
    # 띄어쓰기만 다른 것은 같은 기한으로 본다.
    # shortcut: "12월 7일"과 "12/7"처럼 표기가 다르면 누락으로 본다, 날짜 파서가 필요해지면 교체
    if facts.deadline and _squash(facts.deadline) not in _squash(draft.body):
        problems.append(f"본문에 기한 '{facts.deadline}'이 그대로 들어 있지 않습니다.")
    if facts.recipient_name and facts.recipient_name not in draft.body:
        problems.append(f"본문에 받는 사람 이름 '{facts.recipient_name}'이 없습니다.")
    return problems


def apply_rules(review: DraftReview, problems: list[str]) -> DraftReview:
    """규칙 위반이 있으면 점수를 RULE_CAP_SCORE 이하로 낮추고 위반 내용을 피드백 앞에 붙인다."""
    if not problems:
        return review
    return DraftReview(min(review.score, RULE_CAP_SCORE), " ".join([*problems, review.feedback]))
