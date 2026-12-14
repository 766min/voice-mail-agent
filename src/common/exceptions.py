from enum import StrEnum

from fastapi import status

from common.schemas import ErrorDetail

class ErrorCode(StrEnum):
    BAD_REQUEST = "BAD_REQUEST"
    NOT_FOUND = "NOT_FOUND"
    REQUEST_VALIDATION_ERROR = "REQUEST_VALIDATION_ERROR"
    INTERNAL_SERVER_ERROR = "INTERNAL_SERVER_ERROR"


class AppException(Exception):
    """비즈니스 예외의 기본 클래스. 처리기가 status_code와 APIResponse.fail로 바꾼다."""
    status_code: int = status.HTTP_400_BAD_REQUEST
    error_code: ErrorCode = ErrorCode.BAD_REQUEST
    default_message: str = "잘못된 요청입니다."

    def __init__(self, message: str | None = None, errors: ErrorDetail = None):
        self.message = message or self.default_message
        self.errors = errors
        super().__init__(self.message)


class BadRequestException(AppException):
    pass


class NotFoundException(AppException):
    status_code = status.HTTP_404_NOT_FOUND
    error_code = ErrorCode.NOT_FOUND
    default_message = "리소스를 찾을 수 없습니다."