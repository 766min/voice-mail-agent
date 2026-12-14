from datetime import datetime, timezone
from typing import Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")

ErrorDetail = dict[str, list[str]] | list[str] | None

class APIResponse(BaseModel, Generic[T]):
    success: bool = Field(description="처리 성공 여부")
    code: str = Field(description="비즈니스 식별 코드 (성공 시 OK, 실패 시 에러 코드)")
    message: str = Field(description="설명 메시지")
    errors: ErrorDetail = Field(None, description="세부 오류 내용")
    data: T | None = Field(None, description="응답 데이터")
    responded_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="응답 시각(UTC)",
    )

    @classmethod
    def ok(cls, data: T | None = None, message: str = "요청이 성공적으로 처리되었습니다.") -> "APIResponse[T]":
        return cls(success=True, code="OK", message=message, data=data)

    @classmethod
    def fail(cls, code: str, message: str, errors: ErrorDetail = None) -> "APIResponse[None]":
        return cls(success=False, code=code, message=message, errors=errors)
    