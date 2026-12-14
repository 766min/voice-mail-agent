from fakes import FakeTranscriber, RecordingMailSender, ScriptedMailWriter
from langgraph.checkpoint.memory import InMemorySaver
from voice_mail.domain.mail import Contact, DraftReview, EmailAddress, EmailDraft, MailFacts
from voice_mail.domain.rules import check_rules
from voice_mail.domain.service.rule_checked_writer import RuleCheckedMailWriter
from voice_mail.infrastructure.langgraph.nodes import VoiceMailNodes
from voice_mail.infrastructure.langgraph.workflow import build_workflow_graph
from voice_mail.infrastructure.memory.contact_repository import InMemoryContactRepository

FACTS = MailFacts("김민지", None, "회의 안건 요청", "12월 7일 오후 3시")
GOOD = EmailDraft("회의 안건 요청", "김민지 님, 회의 안건을 12월 7일 오후 3시까지 보내 주세요.")


def test_rules_pass_and_ignore_spacing():
    assert check_rules(FACTS, GOOD) == []
    assert check_rules(FACTS, EmailDraft("s", "김민지 님, 12월7일 오후3시까지 부탁드립니다.")) == []


def test_rules_find_missing_deadline_and_name():
    problems = check_rules(FACTS, EmailDraft("s", "회의 안건을 보내 주세요."))
    assert len(problems) == 2
    assert "기한" in problems[0]
    assert "김민지" in problems[1]


def test_no_deadline_in_facts_means_no_deadline_rule():
    facts = MailFacts("김민지", None, "인사", None)
    assert check_rules(facts, EmailDraft("s", "김민지 님, 안녕하세요.")) == []


async def test_llm_five_is_capped_when_deadline_missing():
    writer = RuleCheckedMailWriter(ScriptedMailWriter(FACTS, [5]))

    review = await writer.critique(FACTS, EmailDraft("s", "김민지 님, 회의 안건을 보내 주세요."))

    assert review.score == 3
    assert review.feedback.startswith("본문에 기한")


async def test_good_draft_keeps_llm_score():
    writer = RuleCheckedMailWriter(ScriptedMailWriter(FACTS, [5]))
    assert await writer.critique(FACTS, GOOD) == DraftReview(5, "기한을 본문에 명시하세요.")


async def test_graph_refines_until_limit_when_rule_keeps_failing():
    # 가짜 작성기 초안에는 기한·이름이 없다. LLM은 계속 5점을 줘도 규칙 때문에 3점으로 묶인다.
    inner = ScriptedMailWriter(FACTS, [5, 5, 5])
    sender = RecordingMailSender()
    contacts = InMemoryContactRepository([Contact("김민지", EmailAddress("minji@example.com"))])
    nodes = VoiceMailNodes(FakeTranscriber("전사문"), RuleCheckedMailWriter(inner), contacts, sender)
    graph = build_workflow_graph(nodes).compile(checkpointer=InMemorySaver())

    out = await graph.ainvoke({"thread_id": "rule-1", "audio_path": "x.wav", "iteration_count": 0}, {"configurable": {"thread_id": "rule-1"}})

    assert out["quality_score"] == 3
    assert out["iteration_count"] == 2      # 보완 한도까지
    assert out["quality_passed"] is False   # 한도 도달로 발송은 하되 미달 표시
    assert len(sender.sent) == 1
