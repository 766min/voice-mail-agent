from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse
from common.schemas import APIResponse
from voice_mail.domain.errors import VoiceMailError
from voice_mail.domain.mail import DomainError

# 도메인 오류 코드 → HTTP 상태. 도메인은 HTTP를 모르므로 바꾸는 표는 presentation에 둔다.
HTTP_STATUS = {
    "INVALID_THREAD_ID": status.HTTP_400_BAD_REQUEST,
    "THREAD_NOT_FOUND": status.HTTP_404_NOT_FOUND,
    "DUPLICATE_THREAD": status.HTTP_409_CONFLICT,
    "AUDIO_TOO_LARGE": status.HTTP_413_CONTENT_TOO_LARGE,
    "UNSUPPORTED_AUDIO": status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
    "MODEL_UNAVAILABLE": status.HTTP_502_BAD_GATEWAY,
    "MAIL_SEND_FAILED": status.HTTP_502_BAD_GATEWAY,
    "INVALID_APPROVAL_TOKEN": status.HTTP_403_FORBIDDEN,
    "NOT_PENDING_APPROVAL": status.HTTP_409_CONFLICT,
    "NOT_PENDING_CHOICE": status.HTTP_409_CONFLICT,
    "INVALID_CONTACT_CHOICE": status.HTTP_400_BAD_REQUEST,
}


def _fail(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status_code, content=APIResponse.fail(code=code, message=message).model_dump(mode="json"))


def register_voice_mail_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(VoiceMailError)
    async def voice_mail_error_handler(request: Request, exc: VoiceMailError):
        return _fail(HTTP_STATUS.get(exc.code, status.HTTP_400_BAD_REQUEST), exc.code, str(exc))

    @app.exception_handler(DomainError)
    async def domain_error_handler(request: Request, exc: DomainError):
        # 모델이 형식에 안 맞는 이메일을 뽑는 등 값 객체 규칙에 걸린 경우
        return _fail(status.HTTP_422_UNPROCESSABLE_CONTENT, "INVALID_MAIL_CONTENT", str(exc))
