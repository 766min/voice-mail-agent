from voice_mail.domain.mail import DraftReview, EmailDraft, MailFacts

class FakeTranscriber:
    def __init__(self, transcript: str):
        self.transcript = transcript

    async def transcribe(self, audio_path: str) -> str:
        return self.transcript

class ScriptedMailWriter:
    """검수 점수를 정해 둔 순서대로 돌려주는 가짜 작성기"""

    def __init__(self, facts: MailFacts, scores: list[int]):
        self.facts = facts
        self.scores = list(scores)
        self.refine_calls = 0

    async def extract(self, transcript: str) -> tuple[MailFacts, EmailDraft]:
        return self.facts, EmailDraft("회의 안건 요청", "회의 안건을 보내 주세요.")

    async def critique(self, facts: MailFacts, draft: EmailDraft) -> DraftReview:
        return DraftReview(self.scores.pop(0), "기한을 본문에 명시하세요.")

    async def refine(self, facts: MailFacts, draft: EmailDraft, review: DraftReview) -> EmailDraft:
        self.refine_calls += 1
        return EmailDraft(draft.subject, f"{draft.body} (보완 {self.refine_calls}회)")

class RecordingMailSender:
    def __init__(self):
        self.sent: list[dict] = []

    async def send(self, thread_id: str, to: str, subject: str, body: str) -> str:
        self.sent.append({"thread_id": thread_id, "to": to, "subject": subject, "body": body})
        return f"simulated_sent:{thread_id}"
