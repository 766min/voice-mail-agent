from pathlib import Path
from evals.prompts import EXTRACT_V1, EXTRACT_V2
from evals.run_evals import run_case, write_reports
from evals.scoring import Case, load_cases, predict_status, score, summarize
from voice_mail.domain.mail import EmailDraft, MailFacts

GOLDEN = Path(__file__).resolve().parent.parent / "evals" / "golden.csv"


def test_golden_set_loads_with_all_categories():
    cases = load_cases(GOLDEN)
    assert {c.category for c in cases} == {"normal", "edge", "failure"}
    assert len({c.id for c in cases}) == len(cases)   # id 중복 없음
    assert all(c.status in {"READY", "NEEDS_CONTACT", "NEEDS_CHOICE"} for c in cases)


def test_v2_only_adds_rules():
    assert EXTRACT_V2.startswith(EXTRACT_V1.split("[금지 조건]")[0])
    assert "골뱅이" in EXTRACT_V2 and "골뱅이" not in EXTRACT_V1


def test_status_prediction_uses_contact_book():
    assert predict_status(MailFacts("김민지", None, "p", None)) == "READY"
    assert predict_status(MailFacts("이서준", None, "p", None)) == "NEEDS_CHOICE"
    assert predict_status(MailFacts("모르는사람", None, "p", None)) == "NEEDS_CONTACT"
    assert predict_status(MailFacts("모르는사람", "new@example.com", "p", None)) == "READY"
    assert predict_status(MailFacts("김민지", "골뱅이", "p", None)) == "INVALID_EMAIL"


def test_score_allows_trailing_kkaji_and_spacing():
    case = Case("x", "normal", "t", "김민지", None, "12월 7일 오후 3시", "READY")
    assert score(case, MailFacts("김민지", None, "p", "12월7일 오후 3시까지")) == {
        "name": True, "email": True, "deadline": True, "status": True,
    }
    wrong = score(case, MailFacts("김민지 님", "MINJI@example.com", "p", None))
    # "김민지 님"은 주소록에 없지만 이메일이 있어 새 연락처(READY)로 판단되므로 status만 맞다
    assert wrong == {"name": False, "email": False, "deadline": False, "status": True}
    assert score(case, MailFacts(None, None, "p", None))["status"] is False   # 이름 없음 → NEEDS_CONTACT


class FixedWriter:
    def __init__(self, facts: MailFacts):
        self.facts = facts

    async def extract(self, transcript: str):
        return self.facts, EmailDraft("s", "b")


class BrokenWriter:
    async def extract(self, transcript: str):
        raise RuntimeError("모델 장애")


async def test_run_case_and_report(tmp_path):
    import asyncio
    case = Case("n1", "normal", "t", "김민지", None, "12월 7일", "READY")
    gate = asyncio.Semaphore(1)
    good = await run_case(FixedWriter(MailFacts("김민지", None, "p", "12월 7일까지")), "v1", case, gate)
    bad = await run_case(BrokenWriter(), "v2", case, gate)

    assert good["status"] and good["deadline"]
    assert bad["error"].startswith("RuntimeError") and not bad["name"]

    summary = summarize([good, bad])
    assert summary["v1"]["all"] == 1.0
    assert summary["v2"]["all"] == 0.0

    report = write_reports([good, bad], summary, tmp_path)
    text = report.read_text(encoding="utf-8")
    assert "| all | 100% | 0% |" in text
    assert "| v2 | n1 | 1 |" in text


async def test_writer_turns_null_string_into_none():
    # 평가에서 본 실패: 모델이 이름 자리에 문자열 "null"을 넣었다.
    from voice_mail.infrastructure.llm.mail_writer import LlmMailWriter
    from voice_mail.infrastructure.llm.schemas import ExtractedMail

    class NullNameModel:
        """with_structured_output만 흉내 내는 가짜 채팅 모델"""
        def with_structured_output(self, schema):
            return self

        async def ainvoke(self, messages):
            return ExtractedMail(recipient_name="null", recipient_email=" ", purpose="p",
                                 deadline="내일까지", subject="s", body="b")

    facts, _ = await LlmMailWriter(NullNameModel()).extract("t")
    assert facts.recipient_name is None
    assert facts.recipient_email is None
    assert facts.deadline == "내일까지"
