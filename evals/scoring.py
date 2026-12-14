"""골든셋 읽기, 채점, 요약. 모델을 부르지 않는 순수 코드라 pytest로 확인한다."""
import csv
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from voice_mail.domain.enums import ContactAction
from voice_mail.domain.mail import Contact, EmailAddress, MailFacts, decide_contact

# 평가용 고정 주소록. 이서준은 일부러 두 명이다(11단계 동명이인).
CONTACT_BOOK = [
    Contact("김민지", EmailAddress("minji@example.com")),
    Contact("박지훈", EmailAddress("jihoon.park@example.com")),
    Contact("이서준", EmailAddress("seojun.lee@example.com")),
    Contact("이서준", EmailAddress("sj.lee@partner.example.com")),
]

FIELDS = ("name", "email", "deadline", "status")

# decide_contact 결과 → 그래프가 다음에 할 일. 발송 단계까지 갈 수 있으면 READY.
STATUS_BY_ACTION = {
    ContactAction.MATCHED: "READY",
    ContactAction.CREATED: "READY",
    ContactAction.UPDATED: "READY",
    ContactAction.UNRESOLVED: "NEEDS_CONTACT",
    ContactAction.AMBIGUOUS: "NEEDS_CHOICE",
}


@dataclass(frozen=True)
class Case:
    id: str
    category: str
    transcript: str
    name: str | None
    email: str | None
    deadline: str | None
    status: str


def load_cases(path: Path) -> list[Case]:
    with path.open(encoding="utf-8", newline="") as f:
        return [
            Case(
                r["id"], r["category"], r["transcript"],
                r["expected_name"] or None, r["expected_email"] or None,
                r["expected_deadline"] or None, r["expected_status"],
            )
            for r in csv.DictReader(f)
        ]


def predict_status(facts: MailFacts) -> str:
    matches = [c for c in CONTACT_BOOK if c.name == facts.recipient_name]
    try:
        action = decide_contact(facts.recipient_name, facts.recipient_email, matches).action
    except ValueError:   # 형식이 틀린 이메일을 뽑으면 DomainError(ValueError)
        return "INVALID_EMAIL"
    return STATUS_BY_ACTION[action]


def _squash(text: str) -> str:
    return "".join(text.split())


def score(case: Case, facts: MailFacts) -> dict[str, bool]:
    """필드별 정답 여부. 기한은 띄어쓰기를 무시하고 기대 문구가 들어 있으면 맞다(뒤의 '까지' 허용)."""
    got_email = facts.recipient_email.strip().lower() if facts.recipient_email else None
    if case.deadline is None or facts.deadline is None:
        deadline_ok = case.deadline is None and facts.deadline is None
    else:
        deadline_ok = _squash(case.deadline) in _squash(facts.deadline)
    return {
        "name": (facts.recipient_name or None) == case.name,
        "email": got_email == case.email,
        "deadline": deadline_ok,
        "status": predict_status(facts) == case.status,
    }


def summarize(rows: list[dict]) -> dict[str, dict[str, float]]:
    """rows: {"version", "category", "name", "email", "deadline", "status", ...}
    결과: {버전: {필드별 정확도, "all": 네 필드 모두 맞은 비율, "category:normal": ...}}"""
    groups: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        groups[row["version"]].append(row)
    summary = {}
    for version, items in groups.items():
        acc = {f: sum(r[f] for r in items) / len(items) for f in FIELDS}
        acc["all"] = sum(all(r[f] for f in FIELDS) for r in items) / len(items)
        for category in sorted({r["category"] for r in items}):
            subset = [r for r in items if r["category"] == category]
            acc[f"category:{category}"] = sum(all(r[f] for f in FIELDS) for r in subset) / len(subset)
        summary[version] = acc
    return summary
