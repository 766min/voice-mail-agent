import operator
from typing import Annotated, TypedDict

class VoiceMailState(TypedDict):
    """체크포인터에 저장되는 상태. 다시 읽을 수 있도록 str·int·bool 같은 기본 타입만 둔다."""
    thread_id: str
    audio_path: str                 # 서버가 저장한 WAV 경로 (오디오 바이트는 상태에 넣지 않는다)
    transcript: str
    recipient_name: str | None
    recipient_email: str | None
    purpose: str
    deadline: str | None
    subject: str
    body: str
    contact_action: str
    quality_score: int
    feedback: str
    iteration_count: int
    # 리듀서: 노드가 돌려준 리스트를 덮어쓰지 않고 기존 리스트 뒤에 이어 붙인다.
    review_history: Annotated[list[dict], operator.add]
    quality_passed: bool
    send_result: str
    status: str | None
    approval_token: str             # 승인 링크용 일회성 토큰 (10단계). 쓰고 나면 빈 문자열
    contact_candidates: list[str]   # 동명이인 후보 이메일 (11단계). 리듀서 없이 덮어쓴다
