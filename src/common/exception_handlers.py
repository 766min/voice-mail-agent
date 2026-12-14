import uuid

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from common.exceptions import AppException, ErrorCode
from common.logger import get_logger, request_id_var
from common.schemas import APIResponse

logger = get_logger(__name__)

def _json(status_code: int, body: APIResponse) -> JSONResponse:
    return JSONResponse(status_code=status_code, content=body.model_dump(mode="json"))

def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppException)
    async def app_exception_handler(request: Request, exc: AppException):
        logger.warning("비즈니스 예외 [%s]: %s (path: %s)", exc.error_code, exc.message, request.url.path)
        return _json(exc.status_code, APIResponse.fail(exc.error_code, exc.message, exc.errors))

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError):
        errors_map: dict[str, list[str]] = {}
        for err in exc.errors():
            loc = ".".join(str(item) for item in err["loc"] if item != "body")
            errors_map.setdefault(loc or "non_field_errors", []).append(err["msg"])
        return _json(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            APIResponse.fail(ErrorCode.REQUEST_VALIDATION_ERROR, "요청 입력값 검증 실패", errors_map),
        )

    # 예상 못 한 예외는 exception_handler(Exception) 대신 이 미들웨어에서 잡는다.
    # Exception 처리기는 ServerErrorMiddleware가 응답 뒤 예외를 다시 던져서 uvicorn이 traceback을 한 번 더 찍는다.
    @app.middleware("http")
    async def request_context_middleware(request: Request, call_next):
        request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]
        token = request_id_var.set(request_id)
        try:
            response = await call_next(request)
        except Exception:
            logger.exception("시스템 오류 발생 (path: %s)", request.url.path)
            response = _json(
                status.HTTP_500_INTERNAL_SERVER_ERROR,
                APIResponse.fail(ErrorCode.INTERNAL_SERVER_ERROR, "서버 내부 오류가 발생했습니다."),
            )
        finally:
            request_id_var.reset(token)
        response.headers["X-Request-ID"] = request_id
        return response
    