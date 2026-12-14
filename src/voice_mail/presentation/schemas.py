from typing import Literal
from pydantic import BaseModel


class MailResultResponse(BaseModel):
    thread_id: str
    status: str | None
    transcript: str | None
    recipient_name: str | None
    recipient_email: str | None
    contact_action: str | None
    subject: str | None
    body: str | None
    quality_score: int | None
    quality_passed: bool | None
    iteration_count: int
    approval_url: str | None = None   # 승인 대기 중일 때만. 토큰은 이 링크 안에만 담긴다.
    contact_candidates: list[str] = []   # 동명이인으로 멈췄을 때 고를 이메일


class ApprovalRequest(BaseModel):
    token: str
    decision: Literal["approve", "edit", "reject"]
    subject: str | None = None
    body: str | None = None
    recipient_email: str | None = None


class ContactChoiceRequest(BaseModel):
    email: str


class HistoryEntryResponse(BaseModel):
    step: int
    next_nodes: list[str]
    status: str | None
    quality_score: int | None
    created_at: str | None
