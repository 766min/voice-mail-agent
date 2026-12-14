import secrets
from langgraph.types import interrupt
from voice_mail.domain.enums import ApprovalAction, ContactAction, MailStatus
from voice_mail.domain.mail import DraftReview, EmailDraft, MailFacts, decide_contact
from voice_mail.domain.service.ports import AudioTranscriber, ContactRepository, MailSender, MailWriter
from voice_mail.domain.state import VoiceMailState

def _facts(state: VoiceMailState) -> MailFacts:
    return MailFacts(
        recipient_name=state["recipient_name"],
        recipient_email=state["recipient_email"],
        purpose=state["purpose"],
        deadline=state["deadline"],
    )

def _draft(state: VoiceMailState) -> EmailDraft:
    return EmailDraft(subject=state["subject"], body=state["body"])

class VoiceMailNodes:
    """그래프 노드 모음. 모델·주소록·발송기를 생성자로 받아 테스트에서는 가짜를 넣는다."""

    def __init__(
        self,
        transcriber: AudioTranscriber,
        writer: MailWriter,
        contacts: ContactRepository,
        sender: MailSender,
    ):
        self._transcriber = transcriber
        self._writer = writer
        self._contacts = contacts
        self._sender = sender

    async def process_audio(self, state: VoiceMailState) -> dict:
        transcript = await self._transcriber.transcribe(state["audio_path"])
        facts, draft = await self._writer.extract(transcript)
        # 노드는 바꾼 필드만 돌려주고, LangGraph가 기존 상태에 합친다.
        return {
            "transcript": transcript,
            "recipient_name": facts.recipient_name,
            "recipient_email": facts.recipient_email,
            "purpose": facts.purpose,
            "deadline": facts.deadline,
            "subject": draft.subject,
            "body": draft.body,
        }

    async def sync_contacts(self, state: VoiceMailState) -> dict:
        name = state["recipient_name"]
        matches = await self._contacts.find_by_name(name) if name else []
        decision = decide_contact(name, state["recipient_email"], matches)

        if decision.action == ContactAction.CREATED:
            await self._contacts.add(decision.contact)
        elif decision.action == ContactAction.UPDATED:
            await self._contacts.change_email(decision.contact.name, decision.contact.email)

        if decision.action == ContactAction.AMBIGUOUS:
            return {
                "contact_action": decision.action.value,
                "contact_candidates": [c.email.value for c in matches],
                "status": MailStatus.NEEDS_CHOICE.value,
            }
        if decision.contact is None:
            return {"contact_action": decision.action.value, "status": MailStatus.NEEDS_CONTACT.value}
        return {"contact_action": decision.action.value, "recipient_email": decision.contact.email.value}

    async def critique_draft(self, state: VoiceMailState) -> dict:
        review = await self._writer.critique(_facts(state), _draft(state))
        return {
            "quality_score": review.score,
            "feedback": review.feedback,
            "review_history": [{"iteration": state["iteration_count"], "score": review.score, "feedback": review.feedback}],
        }

    async def refine_draft(self, state: VoiceMailState) -> dict:
        review = DraftReview(state["quality_score"], state["feedback"])
        revised = await self._writer.refine(_facts(state), _draft(state), review)
        return {
            "subject": revised.subject,
            "body": revised.body,
            "iteration_count": state["iteration_count"] + 1,
        }

    async def send_email(self, state: VoiceMailState) -> dict:
        result = await self._sender.send(
            thread_id=state["thread_id"],
            to=state["recipient_email"],
            subject=state["subject"],
            body=state["body"],
        )
        return {
            "quality_passed": DraftReview(state["quality_score"], state["feedback"]).passes,
            "send_result": result,
            "status": MailStatus.SENT.value,
        }

    async def prepare_approval(self, state: VoiceMailState) -> dict:
        # 토큰은 interrupt가 없는 이 노드에서 한 번만 만든다.
        # interrupt가 있는 노드는 재개될 때 처음부터 다시 실행되므로, 거기서 만들면 토큰이 바뀐다.
        return {"approval_token": secrets.token_urlsafe(32), "status": MailStatus.PENDING_APPROVAL.value}

    async def await_approval(self, state: VoiceMailState) -> dict:
        # 여기서 그래프가 멈추고 체크포인트가 저장된다. Command(resume=값)으로 재개하면 그 값이 반환된다.
        decision = interrupt({"thread_id": state["thread_id"], "to": state["recipient_email"], "subject": state["subject"]})
        update = {"approval_token": ""}   # 쓴 토큰은 지워서 같은 링크로 두 번 결정하지 못하게 한다
        if decision["action"] == ApprovalAction.REJECT:
            return {**update, "status": MailStatus.REJECTED.value}
        if decision["action"] == ApprovalAction.EDIT:
            update |= {"subject": decision["subject"], "body": decision["body"]}
            if decision.get("recipient_email"):
                update["recipient_email"] = decision["recipient_email"]
        return update

    async def choose_contact(self, state: VoiceMailState) -> dict:
        # interrupt만 부르는 노드. 재개 값 {"email": ...}은 응용 서비스가 후보 중 하나인지 확인한 뒤 넘긴다.
        choice = interrupt({"thread_id": state["thread_id"], "candidates": state["contact_candidates"]})
        return {
            "recipient_email": choice["email"],
            "contact_action": ContactAction.MATCHED.value,
            "status": None,   # 선택이 끝났으니 NEEDS_CHOICE를 지운다. 이후 노드가 다시 채운다
        }
