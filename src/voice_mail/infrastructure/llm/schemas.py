from pydantic import BaseModel, Field

# 모델이 돌려줄 JSON 모양. 도메인 객체가 아니라 "모델과의 계약"이라 infrastructure에 둔다.
# 기본값 없이 `str | None`으로 두면 키는 항상 오고 값만 null일 수 있다(strict JSON Schema 조건).


class ExtractedMail(BaseModel):
    recipient_name: str | None = Field(description="받는 사람 이름. 호칭(님, 씨)은 뺀다. 말하지 않았으면 null")
    recipient_email: str | None = Field(description="메모에서 말한 이메일 주소. 말하지 않았으면 null")
    purpose: str = Field(description="메일을 보내는 목적 한 문장")
    deadline: str | None = Field(description="메모에서 말한 마감 시점 그대로. 없으면 null")
    subject: str = Field(description="메일 제목")
    body: str = Field(description="메일 본문 (인사말-본론-맺음말)")


class ReviewResult(BaseModel):
    score: int = Field(ge=1, le=5, description="1~5점")
    feedback: str = Field(description="고칠 점. 고칠 것이 없으면 '없음'")


class RevisedDraft(BaseModel):
    subject: str = Field(description="고친 메일 제목")
    body: str = Field(description="고친 메일 본문")
