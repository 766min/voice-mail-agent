from pathlib import Path
from typing import Annotated, Literal
from fastapi import APIRouter, Depends, File, Form, Request, UploadFile, status
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from voice_mail.application.service import VoiceMailApplicationService
from voice_mail.domain.approval import ApprovalDecision
from voice_mail.domain.audio import MAX_AUDIO_BYTES
from voice_mail.domain.enums import ApprovalAction
from voice_mail.domain.errors import VoiceMailError
from voice_mail.domain.mail import DomainError
from voice_mail.presentation.dependencies import provide_voice_mail_service
from voice_mail.presentation.error_handlers import HTTP_STATUS
from voice_mail.presentation.routers.v1.router import approval_url

# Jinja2Templates는 .html 파일을 자동 이스케이프한다. 전사문에 <script>가 있어도 글자로 보인다.
templates = Jinja2Templates(directory=Path(__file__).resolve().parent.parent / "templates")
router = APIRouter(tags=["Voice Mail Web"])
Service = Annotated[VoiceMailApplicationService, Depends(provide_voice_mail_service)]


def error_page(request: Request, exc: VoiceMailError, **context):
    return templates.TemplateResponse(
        request, "index.html", {"error": str(exc), **context},
        status_code=HTTP_STATUS.get(exc.code, status.HTTP_400_BAD_REQUEST),
    )


def result_redirect(request: Request, thread_id: str) -> RedirectResponse:
    # POST 뒤에는 결과 화면으로 보낸다(303). 새로고침해도 POST가 다시 일어나지 않는다.
    return RedirectResponse(request.url_for("result_page", thread_id=thread_id), status_code=status.HTTP_303_SEE_OTHER)


@router.get("/")
async def index(request: Request):
    return templates.TemplateResponse(request, "index.html")


@router.get("/live")
async def live(request: Request):
    """WebSocket으로 진행 상황을 보며 처리하는 화면"""
    return templates.TemplateResponse(request, "live.html")


@router.post("/voice-mail")
async def submit(
    request: Request,
    service: Service,
    thread_id: Annotated[str, Form()],
    audio: Annotated[UploadFile, File()],
):
    try:
        await service.process(thread_id, await audio.read(MAX_AUDIO_BYTES + 1))
    except VoiceMailError as exc:
        return error_page(request, exc, thread_id=thread_id)
    return result_redirect(request, thread_id)


@router.get("/voice-mail/{thread_id}", name="result_page")
async def result_page(request: Request, thread_id: str, service: Service):
    try:
        result = await service.result(thread_id)
        history = await service.history(thread_id)
    except VoiceMailError as exc:
        return error_page(request, exc)
    return templates.TemplateResponse(
        request, "result.html", {"r": result, "history": history, "approval_url": approval_url(request, result)},
    )


@router.post("/voice-mail/{thread_id}/contact-choice")
async def contact_choice_submit(request: Request, thread_id: str, service: Service, email: Annotated[str, Form()]):
    try:
        await service.choose_contact(thread_id, email)
    except VoiceMailError as exc:
        return error_page(request, exc)
    return result_redirect(request, thread_id)


@router.get("/voice-mail/{thread_id}/approve", name="approval_page")
async def approval_page(request: Request, thread_id: str, token: str, service: Service):
    """승인 링크가 여는 화면. GET은 보여 주기만 한다(메신저 미리보기 등이 링크를 열어도 발송되지 않게)."""
    try:
        result = await service.approval(thread_id, token)
    except VoiceMailError as exc:
        return error_page(request, exc)
    return templates.TemplateResponse(request, "approve.html", {"r": result, "token": token})


@router.post("/voice-mail/{thread_id}/approve")
async def approval_submit(
    request: Request,
    thread_id: str,
    service: Service,
    token: Annotated[str, Form()],
    decision: Annotated[Literal["approve", "edit", "reject"], Form()],
    subject: Annotated[str, Form()] = "",
    body: Annotated[str, Form()] = "",
    recipient_email: Annotated[str, Form()] = "",
):
    try:
        choice = ApprovalDecision(ApprovalAction(decision), subject, body, recipient_email or None)
        await service.decide(thread_id, token, choice)
    except VoiceMailError as exc:
        return error_page(request, exc)
    except DomainError as exc:   # 수정 내용이 비었거나 주소 형식이 틀림 → 같은 화면에 오류와 함께 다시
        result = await service.approval(thread_id, token)
        return templates.TemplateResponse(
            request, "approve.html", {"r": result, "token": token, "error": str(exc)},
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )
    return result_redirect(request, thread_id)
