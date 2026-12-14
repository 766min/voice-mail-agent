from dataclasses import asdict
from typing import Annotated
from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from starlette.requests import HTTPConnection
from common.schemas import APIResponse
from voice_mail.application.service import VoiceMailApplicationService
from voice_mail.domain.approval import ApprovalDecision
from voice_mail.domain.audio import MAX_AUDIO_BYTES
from voice_mail.domain.enums import ApprovalAction
from voice_mail.domain.service.workflow_service import MailResult
from voice_mail.presentation.dependencies import provide_voice_mail_service
from voice_mail.presentation.schemas import ApprovalRequest, ContactChoiceRequest, HistoryEntryResponse, MailResultResponse

router = APIRouter(prefix="/v1/voice-mail", tags=["Voice Mail API"])
Service = Annotated[VoiceMailApplicationService, Depends(provide_voice_mail_service)]


def approval_url(request: HTTPConnection, result: MailResult) -> str | None:
    """승인 대기 중이면 화면 라우터의 승인 페이지 주소를 만든다. request는 HTTP 요청이나 WebSocket."""
    if not result.approval_token:
        return None
    url = request.url_for("approval_page", thread_id=result.thread_id)
    # WebSocket에서 만들면 ws:// 주소가 나온다. 승인 화면은 브라우저로 여는 http(s) 페이지다.
    if url.scheme in ("ws", "wss"):
        url = url.replace(scheme="https" if url.scheme == "wss" else "http")
    return str(url.include_query_params(token=result.approval_token))


def to_response(request: HTTPConnection, result: MailResult) -> MailResultResponse:
    # MailResultResponse에 approval_token 칸이 없으므로 토큰 자체는 응답에 실리지 않는다.
    return MailResultResponse(**asdict(result), approval_url=approval_url(request, result))


@router.post("/process", response_model=APIResponse[MailResultResponse])
async def process_voice_mail(
    request: Request,
    service: Service,
    thread_id: Annotated[str, Form()],
    audio: Annotated[UploadFile, File()],
):
    # 한도보다 1바이트만 더 읽는다. 그보다 길면 한도 초과로 판단할 수 있다.
    data = await audio.read(MAX_AUDIO_BYTES + 1)
    result = await service.process(thread_id, data)
    return APIResponse.ok(data=to_response(request, result))


@router.post("/{thread_id}/approval", response_model=APIResponse[MailResultResponse])
async def decide_approval(request: Request, thread_id: str, body: ApprovalRequest, service: Service):
    decision = ApprovalDecision(ApprovalAction(body.decision), body.subject, body.body, body.recipient_email)
    result = await service.decide(thread_id, body.token, decision)
    return APIResponse.ok(data=to_response(request, result))


@router.post("/{thread_id}/contact-choice", response_model=APIResponse[MailResultResponse])
async def choose_contact(request: Request, thread_id: str, body: ContactChoiceRequest, service: Service):
    result = await service.choose_contact(thread_id, body.email)
    return APIResponse.ok(data=to_response(request, result))


@router.get("/{thread_id}/history", response_model=APIResponse[list[HistoryEntryResponse]])
async def get_history(thread_id: str, service: Service):
    entries = await service.history(thread_id)
    return APIResponse.ok(data=[HistoryEntryResponse(**asdict(e)) for e in entries])
