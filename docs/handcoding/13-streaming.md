# 13단계. 챌린지: WebSocket으로 진행 상황 스트리밍

> **완료 기준:** `uv run pytest`가 누적 49개 통과한다. 브라우저에서 `http://127.0.0.1:8000/live`로 WAV를 처리하면 "전사 + 사실 추출 + 초안 완료 → 주소록 확인 완료 → 검수 완료 · 점수 N → …"가 노드가 끝날 때마다 한 줄씩 나타나고, 마지막에 상태와 결과 화면 링크가 나온다.

## 이 단계의 문제

- 처리 한 건에 전사, 추출, 검수, 보완까지 모델 호출이 여러 번 있다. 지금 화면은 다 끝날 때까지 아무 반응이 없다. 사용자는 멈춘 건지 기다려야 하는 건지 모른다.
- 노드가 끝날 때마다 서버가 **먼저** 알려 줘야 한다. HTTP 요청-응답 한 번으로는 안 되므로 연결을 열어 두는 WebSocket을 쓴다(교안 5장 3강).
- 이때 상태를 통째로 보내면 안 된다. 상태에는 전사문 전체와 10단계 승인 토큰이 들어 있다.

```mermaid
sequenceDiagram
    participant B as 브라우저 /live
    participant W as ws.py
    participant S as 응용 서비스
    participant G as 그래프 astream(updates)
    B->>W: WebSocket 연결 /ws/voice-mail/{thread_id}
    B->>W: WAV 바이트 (메시지 한 개)
    W->>S: process_stream(): 검사 → 중복 확인 → 저장
    loop 노드가 끝날 때마다
        G-->>S: {노드: 바뀐 값}
        S-->>W: ProgressEvent(node, status, 점수, 보완 횟수)
        W-->>B: {"type": "progress", ...}
    end
    W-->>B: {"type": "done", "result": {..., approval_url}}
    Note over W,B: 실패하면 {"type": "error", code, message}
```

## 개념 노트

### `astream(stream_mode="updates")`

교안: Ch5 [3장 6강 실시간 스트리밍](https://app.notion.com/p/e27d7350d192831c9a9481f2e661dd18), [5장 3강 API 서빙](https://app.notion.com/p/1e6d7350d19282d28c8981461d8f0fdf)

- `updates` 모드는 노드 하나가 끝날 때마다 `{노드 이름: 그 노드가 돌려준 값}`을 하나씩 내보낸다(3장 6강). 진행 표시에는 이것이 딱 맞다. `values` 모드는 매번 전체 상태를 보내서 무겁다.
- `interrupt()`로 멈추면 `{"__interrupt__": (...)}` 조각이 온다. 노드가 아니므로 건너뛰고, 멈춘 결과는 마지막 `done` 메시지의 `status`(`PENDING_APPROVAL`, `NEEDS_CHOICE`)와 `approval_url`로 알린다.
- 아무것도 바꾸지 않은 노드는 값이 `None`일 수 있어 `update or {}`로 받는다.

### 상태를 그대로 보내지 않는다 (교안과 다른 부분)

- 교안 5장 3강은 `send_json(update)`로 노드 결과를 그대로 보낸다. 이 프로젝트에서 그렇게 하면 `prepare_approval`의 결과에 들어 있는 **승인 토큰**이 진행 메시지로 나간다. 그러면 결과 화면 없이도 승인할 수 있다.
- 그래서 엔진이 화면에 필요한 값만 골라 `ProgressEvent(node, status, quality_score, iteration_count)`로 바꾼다. 도메인의 값 객체라서 presentation은 LangGraph의 조각 모양을 모른다.
- 마지막 결과도 5단계와 같은 `to_response`를 거친다. 토큰은 `approval_url` 안에만 있다.

### 검사·저장은 기존 처리와 같은 코드로

- 응용 서비스의 검사 → 중복 확인 → 저장 부분을 `_accept`로 빼서 `process`(한 번에)와 `process_stream`(스트리밍)이 같이 쓴다. 업로드 규칙이 두 군데로 갈라지지 않는다.
- `process_stream`은 `async def` 안에 `yield`가 있는 **비동기 제너레이터**다. 라우터는 `async for`로 하나씩 받는다.

### WebSocket 라우터에서 오류 다루기

- WebSocket은 HTTP 상태 코드가 없다. 그래서 5단계 `exception_handler`가 동작하지 않는다. 라우터에서 직접 잡아 `{"type": "error", "code": ..., "message": ...}`로 보내고 연결을 닫는다. 코드 이름은 REST API와 같다(`UNSUPPORTED_AUDIO`, `MODEL_UNAVAILABLE`, …).
- 클라이언트가 먼저 끊으면 `WebSocketDisconnect`가 난다. 그러면 그래프 실행도 멈추고, 마지막 체크포인트까지는 이력에 남는다(5단계에서 모델 실패로 멈춘 것과 같다).
- `Depends`는 WebSocket 라우트에서도 쓸 수 있다. 그래서 `dependency_overrides`로 테스트용 서비스를 끼우는 방법도 그대로다([FastAPI WebSockets](https://fastapi.tiangolo.com/advanced/websockets/)).

### 승인 링크가 `ws://`로 나오는 문제 (검증 중 발견)

- `approval_url`은 `request.url_for(...)`로 만든다. WebSocket 연결에서 부르면 기준 주소의 scheme이 `ws`라서 `ws://…/approve?token=…`이 나온다. 브라우저로 열 수 없는 주소다.
- 그래서 scheme이 `ws`/`wss`면 `http`/`https`로 바꾼다. `approval_url`이 HTTP 요청과 WebSocket을 모두 받도록 인자 타입을 둘의 부모인 `HTTPConnection`으로 바꿨다.

### 화면 쪽 JavaScript

- 파일을 `file.arrayBuffer()`로 읽어 `ws.send()`로 바이너리 메시지 한 개를 보낸다. 서버는 `receive_bytes()`로 받는다.
- 서버 값을 화면에 넣을 때는 `textContent`를 쓴다. `innerHTML`을 쓰면 메시지 안의 HTML이 실행될 수 있다.

## 코드

### 1. `src/voice_mail/domain/service/workflow_service.py` — 전체 교체

`ProgressEvent`와 포트의 `stream`이 추가됐다.

```py
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Protocol, runtime_checkable
from voice_mail.domain.approval import ApprovalDecision


@dataclass(frozen=True)
class MailResult:
    """그래프 실행 결과를 응용 서비스에 넘기는 값. LangGraph 상태를 그대로 노출하지 않는다."""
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
    approval_token: str | None = None   # 승인 대기 중일 때만 값이 있다. 응답에는 링크로만 나간다.
    contact_candidates: tuple[str, ...] = ()   # 동명이인으로 멈췄을 때 고를 수 있는 이메일


@dataclass(frozen=True)
class HistoryEntry:
    step: int
    next_nodes: tuple[str, ...]
    status: str | None
    quality_score: int | None
    created_at: str | None


@dataclass(frozen=True)
class ProgressEvent:
    """노드 하나가 끝났다는 알림. 화면에 보여 줄 값만 담는다(전사문·토큰은 넣지 않는다)."""
    node: str
    status: str | None
    quality_score: int | None
    iteration_count: int | None


@runtime_checkable
class VoiceMailWorkflow(Protocol):
    """워크플로 엔진 포트. 응용 서비스는 LangGraph를 모르고 이 약속만 안다."""

    async def exists(self, thread_id: str) -> bool: ...

    async def run(self, thread_id: str, audio_path: str) -> MailResult: ...

    def stream(self, thread_id: str, audio_path: str) -> AsyncIterator[ProgressEvent]:
        """run과 같은 실행이지만 노드가 끝날 때마다 ProgressEvent를 내보낸다."""
        ...

    async def history(self, thread_id: str) -> list[HistoryEntry]: ...

    async def latest(self, thread_id: str) -> MailResult | None: ...

    async def pending_approval(self, thread_id: str) -> MailResult | None:
        """승인 대기로 멈춰 있으면 그 시점 결과, 아니면 None"""
        ...

    async def resume_approval(self, thread_id: str, decision: ApprovalDecision) -> MailResult: ...

    async def pending_choice(self, thread_id: str) -> MailResult | None:
        """동명이인 선택 대기로 멈춰 있으면 그 시점 결과, 아니면 None"""
        ...

    async def resume_choice(self, thread_id: str, email: str) -> MailResult: ...
```

### 2. `src/voice_mail/infrastructure/langgraph/engine.py` — 전체 교체

`stream` 메서드가 추가됐다.

```py
from collections.abc import AsyncIterator, Callable
from dataclasses import asdict
from langchain_core.callbacks import BaseCallbackHandler
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import StateGraph
from langgraph.types import Command
from voice_mail.domain.approval import ApprovalDecision
from voice_mail.domain.service.workflow_service import HistoryEntry, MailResult, ProgressEvent


def to_result(thread_id: str, values: dict) -> MailResult:
    return MailResult(
        thread_id=thread_id,
        status=values.get("status"),
        transcript=values.get("transcript"),
        recipient_name=values.get("recipient_name"),
        recipient_email=values.get("recipient_email"),
        contact_action=values.get("contact_action"),
        subject=values.get("subject"),
        body=values.get("body"),
        quality_score=values.get("quality_score"),
        quality_passed=values.get("quality_passed"),
        iteration_count=values.get("iteration_count", 0),
        approval_token=values.get("approval_token") or None,
        contact_candidates=tuple(values.get("contact_candidates") or ()),
    )


class LangGraphVoiceMailEngine:
    """VoiceMailWorkflow 포트의 LangGraph 구현.

    풀은 앱이 시작된 뒤(lifespan)에 열리므로, 체크포인터와 compile은 처음 쓸 때 한 번만 한다.
    callbacks_factory를 주면 그래프를 실행할 때마다 추적 콜백(Langfuse 등) 목록을 새로 받아 붙인다.
    """

    def __init__(
        self,
        builder: StateGraph,
        checkpointer_factory: Callable[[], BaseCheckpointSaver],
        callbacks_factory: Callable[[], list[BaseCallbackHandler]] | None = None,
    ):
        self._builder = builder
        self._checkpointer_factory = checkpointer_factory
        self._callbacks_factory = callbacks_factory
        self._app = None

    def _graph(self):
        if self._app is None:
            self._app = self._builder.compile(checkpointer=self._checkpointer_factory())
        return self._app

    @staticmethod
    def _config(thread_id: str) -> dict:
        return {"configurable": {"thread_id": thread_id}}

    def _run_config(self, thread_id: str, tags: list[str]) -> dict:
        """실행용 config. 조회(aget_state)에는 추적이 필요 없어 _config를 그대로 쓴다."""
        config = self._config(thread_id)
        callbacks = self._callbacks_factory() if self._callbacks_factory else []
        if callbacks:   # 추적이 꺼져 있으면 빈 목록이 온다
            config["callbacks"] = callbacks
            # CallbackHandler가 읽는 약속된 키. 같은 thread_id의 실행들이 한 세션으로 묶인다.
            config["metadata"] = {"langfuse_session_id": thread_id, "langfuse_tags": tags}
        return config

    async def exists(self, thread_id: str) -> bool:
        snapshot = await self._graph().aget_state(self._config(thread_id))
        return snapshot.created_at is not None  # 저장된 체크포인트가 없으면 None

    async def run(self, thread_id: str, audio_path: str) -> MailResult:
        start = {"thread_id": thread_id, "audio_path": audio_path, "iteration_count": 0}
        values = await self._graph().ainvoke(start, self._run_config(thread_id, ["voice-mail", "process"]))
        return to_result(thread_id, values)

    async def stream(self, thread_id: str, audio_path: str) -> AsyncIterator[ProgressEvent]:
        start = {"thread_id": thread_id, "audio_path": audio_path, "iteration_count": 0}
        config = self._run_config(thread_id, ["voice-mail", "stream"])
        # updates 모드: 노드가 끝날 때마다 {노드 이름: 그 노드가 돌려준 값}이 하나씩 온다.
        async for chunk in self._graph().astream(start, config, stream_mode="updates"):
            for node, update in chunk.items():
                if node.startswith("__"):   # "__interrupt__": 승인·선택 대기로 멈춤. 최종 결과로 따로 알린다
                    continue
                update = update or {}       # 아무것도 안 바꾼 노드는 None이 올 수 있다
                yield ProgressEvent(node, update.get("status"), update.get("quality_score"), update.get("iteration_count"))

    async def latest(self, thread_id: str) -> MailResult | None:
        snapshot = await self._graph().aget_state(self._config(thread_id))
        if snapshot.created_at is None:
            return None
        return to_result(thread_id, snapshot.values)

    async def _paused_at(self, thread_id: str, node: str) -> MailResult | None:
        snapshot = await self._graph().aget_state(self._config(thread_id))
        # 멈춘 그래프의 snapshot.next에는 다음에 실행할(=멈춘) 노드 이름이 들어 있다.
        if node not in snapshot.next:
            return None
        return to_result(thread_id, snapshot.values)

    async def pending_approval(self, thread_id: str) -> MailResult | None:
        return await self._paused_at(thread_id, "await_approval")

    async def pending_choice(self, thread_id: str) -> MailResult | None:
        return await self._paused_at(thread_id, "choose_contact")

    async def resume_choice(self, thread_id: str, email: str) -> MailResult:
        config = self._run_config(thread_id, ["voice-mail", "contact-choice"])
        values = await self._graph().ainvoke(Command(resume={"email": email}), config)
        return to_result(thread_id, values)

    async def resume_approval(self, thread_id: str, decision: ApprovalDecision) -> MailResult:
        # 재개 값은 체크포인트에 저장되므로 기본 타입 dict로 바꿔 넘긴다.
        resume = {**asdict(decision), "action": decision.action.value}
        values = await self._graph().ainvoke(Command(resume=resume), self._run_config(thread_id, ["voice-mail", "approval"]))
        return to_result(thread_id, values)

    async def history(self, thread_id: str) -> list[HistoryEntry]:
        return [
            HistoryEntry(
                step=s.metadata.get("step", -1),
                next_nodes=tuple(s.next),
                status=s.values.get("status"),
                quality_score=s.values.get("quality_score"),
                created_at=s.created_at,
            )
            async for s in self._graph().aget_state_history(self._config(thread_id))
        ]
```

### 3. `src/voice_mail/application/service.py` — 전체 교체

`_accept`로 검사·저장을 묶고 `process_stream`을 추가했다.

```py
import secrets
from collections.abc import AsyncIterator
from voice_mail.domain.approval import ApprovalDecision
from voice_mail.domain.audio import check_thread_id, check_wav
from voice_mail.domain.errors import (
    DuplicateThread,
    InvalidApprovalToken,
    InvalidContactChoice,
    NotPendingApproval,
    NotPendingChoice,
    ThreadNotFound,
)
from voice_mail.domain.mail import EmailAddress
from voice_mail.domain.service.ports import AudioStorage
from voice_mail.domain.service.workflow_service import HistoryEntry, MailResult, ProgressEvent, VoiceMailWorkflow


class VoiceMailApplicationService:
    """유스케이스 순서만 안다: 검사 → 저장 → 그래프 실행. FastAPI도 LangGraph도 모른다."""

    def __init__(self, workflow: VoiceMailWorkflow, storage: AudioStorage):
        self._workflow = workflow
        self._storage = storage

    async def _accept(self, thread_id: str, audio: bytes) -> str:
        """검사 → 중복 확인 → 저장. 처리 방식(한 번에 / 스트리밍)과 관계없이 같다."""
        check_thread_id(thread_id)
        check_wav(audio)
        if await self._workflow.exists(thread_id):
            raise DuplicateThread(f"이미 사용한 thread_id입니다: {thread_id}")
        return await self._storage.save(thread_id, audio)

    async def process(self, thread_id: str, audio: bytes) -> MailResult:
        path = await self._accept(thread_id, audio)
        return await self._workflow.run(thread_id, path)

    async def process_stream(self, thread_id: str, audio: bytes) -> AsyncIterator[ProgressEvent]:
        path = await self._accept(thread_id, audio)
        async for event in self._workflow.stream(thread_id, path):
            yield event

    async def result(self, thread_id: str) -> MailResult:
        check_thread_id(thread_id)
        latest = await self._workflow.latest(thread_id)
        if latest is None:
            raise ThreadNotFound(f"실행 이력이 없습니다: {thread_id}")
        return latest

    async def approval(self, thread_id: str, token: str) -> MailResult:
        """승인 링크 확인. 승인 대기 중이고 토큰이 맞을 때만 초안을 돌려준다."""
        check_thread_id(thread_id)
        pending = await self._workflow.pending_approval(thread_id)
        if pending is None:
            if not await self._workflow.exists(thread_id):
                raise ThreadNotFound(f"실행 이력이 없습니다: {thread_id}")
            raise NotPendingApproval(f"승인 대기 중인 메일이 아닙니다: {thread_id}")
        # 비교 시간이 같은 글자 수에 따라 달라지지 않게 compare_digest를 쓴다. 바이트로 바꿔 비ASCII 입력도 받는다.
        if not secrets.compare_digest(token.encode(), (pending.approval_token or "").encode()):
            raise InvalidApprovalToken("승인 링크가 올바르지 않습니다.")
        return pending

    async def decide(self, thread_id: str, token: str, decision: ApprovalDecision) -> MailResult:
        # shortcut: 같은 링크로 동시에 두 번 누르면 둘 다 확인을 통과할 수 있다, 실서비스면 thread_id 단위 잠금 추가
        await self.approval(thread_id, token)
        return await self._workflow.resume_approval(thread_id, decision)

    async def choose_contact(self, thread_id: str, email: str) -> MailResult:
        """동명이인 중 한 명을 고르고 재개한다. 발송 여부는 뒤의 승인 단계가 다시 막는다."""
        check_thread_id(thread_id)
        pending = await self._workflow.pending_choice(thread_id)
        if pending is None:
            if not await self._workflow.exists(thread_id):
                raise ThreadNotFound(f"실행 이력이 없습니다: {thread_id}")
            raise NotPendingChoice(f"수신자 선택을 기다리는 메일이 아닙니다: {thread_id}")
        chosen = EmailAddress(email).value   # 형식이 틀리면 DomainError(422)
        if chosen not in pending.contact_candidates:
            raise InvalidContactChoice(f"후보에 없는 주소입니다: {email}")
        return await self._workflow.resume_choice(thread_id, chosen)

    async def history(self, thread_id: str) -> list[HistoryEntry]:
        check_thread_id(thread_id)
        entries = await self._workflow.history(thread_id)
        if not entries:
            raise ThreadNotFound(f"실행 이력이 없습니다: {thread_id}")
        return entries
```

### 4. `src/voice_mail/presentation/routers/v1/router.py` — 전체 교체

`approval_url`, `to_response`가 `HTTPConnection`을 받고, `ws` scheme을 고친다.

```py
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
```

### 5. `src/voice_mail/presentation/routers/ws.py` — 새 파일

```py
from dataclasses import asdict
from typing import Annotated
from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect
from voice_mail.application.service import VoiceMailApplicationService
from voice_mail.domain.audio import MAX_AUDIO_BYTES
from voice_mail.domain.errors import VoiceMailError
from voice_mail.domain.mail import DomainError
from voice_mail.presentation.dependencies import provide_voice_mail_service
from voice_mail.presentation.routers.v1.router import to_response

router = APIRouter(tags=["Voice Mail Stream"])
Service = Annotated[VoiceMailApplicationService, Depends(provide_voice_mail_service)]


@router.websocket("/ws/voice-mail/{thread_id}")
async def voice_mail_stream(websocket: WebSocket, thread_id: str, service: Service):
    """클라이언트가 WAV 바이트를 한 번 보내면, 노드가 끝날 때마다 진행 상황을 JSON으로 보낸다.

    보내는 메시지: {"type": "progress", node, status, quality_score, iteration_count}
                 → 마지막에 {"type": "done", "result": {...}} 또는 {"type": "error", code, message}
    """
    await websocket.accept()
    try:
        audio = await websocket.receive_bytes()
        async for event in service.process_stream(thread_id, audio[: MAX_AUDIO_BYTES + 1]):
            await websocket.send_json({"type": "progress", **asdict(event)})
        result = await service.result(thread_id)
        await websocket.send_json({"type": "done", "result": to_response(websocket, result).model_dump()})
    except WebSocketDisconnect:
        # 클라이언트가 먼저 끊었다. 그래프도 여기서 멈추고, 마지막 체크포인트까지는 이력에 남는다.
        return
    except VoiceMailError as exc:
        await websocket.send_json({"type": "error", "code": exc.code, "message": str(exc)})
    except DomainError as exc:
        await websocket.send_json({"type": "error", "code": "INVALID_MAIL_CONTENT", "message": str(exc)})
    await websocket.close()
```

### 6. `src/voice_mail/presentation/routers/web.py` — 전체 교체

`GET /live`가 추가됐다.

```py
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
```

### 7. `src/voice_mail/presentation/templates/live.html` — 새 파일

```html
{% extends "base.html" %}
{% block title %}실시간 처리{% endblock %}
{% block content %}
<form id="live-form">
  <label for="thread_id">thread_id (영문·숫자·_·-)</label>
  <input type="text" id="thread_id" required>
  <label for="audio">음성 메모 (WAV, 5 MiB 이하)</label>
  <input type="file" id="audio" accept=".wav,audio/wav" required>
  <button type="submit">처리하기</button>
</form>
<ol id="log" aria-live="polite"></ol>
<p id="final"></p>
<script>
  // 노드 이름 → 화면에 보일 말
  const LABELS = {
    process_audio: "전사 + 사실 추출 + 초안",
    sync_contacts: "주소록 확인",
    choose_contact: "수신자 선택",
    critique_draft: "검수",
    refine_draft: "보완",
    prepare_approval: "승인 링크 준비",
    await_approval: "승인 반영",
    send_email: "발송",
  };
  const log = document.getElementById("log");
  const finalBox = document.getElementById("final");

  function line(text) {
    const li = document.createElement("li");
    li.textContent = text;   // textContent: 서버 값이 HTML로 해석되지 않는다
    log.appendChild(li);
  }

  document.getElementById("live-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    log.replaceChildren();
    finalBox.textContent = "";
    const threadId = document.getElementById("thread_id").value.trim();
    const file = document.getElementById("audio").files[0];
    const scheme = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${scheme}://${location.host}/ws/voice-mail/${encodeURIComponent(threadId)}`);

    ws.onopen = async () => ws.send(await file.arrayBuffer());
    ws.onmessage = (message) => {
      const data = JSON.parse(message.data);
      if (data.type === "progress") {
        let text = `${LABELS[data.node] || data.node} 완료`;
        if (data.quality_score !== null) text += ` · 점수 ${data.quality_score}`;
        if (data.status) text += ` · ${data.status}`;
        line(text);
      } else if (data.type === "done") {
        finalBox.textContent = `끝: ${data.result.status || "멈춤"} `;
        const link = document.createElement("a");
        link.href = `/voice-mail/${encodeURIComponent(threadId)}`;
        link.textContent = "결과 화면 열기";
        finalBox.appendChild(link);
      } else if (data.type === "error") {
        finalBox.textContent = `오류 ${data.code}: ${data.message}`;
      }
    };
    ws.onerror = () => { finalBox.textContent = "연결 오류"; };
  });
</script>
{% endblock %}
```

### 8. `src/voice_mail/presentation/templates/index.html` — 전체 교체

실시간 화면 링크 한 줄.

```html
{% extends "base.html" %}
{% block content %}
{% if error %}<p class="error">{{ error }}</p>{% endif %}
<form method="post" action="/voice-mail" enctype="multipart/form-data">
  <label for="thread_id">thread_id (영문·숫자·_·-)</label>
  <input type="text" id="thread_id" name="thread_id" value="{{ thread_id or '' }}" required>
  <label for="audio">음성 메모 (WAV, 5 MiB 이하)</label>
  <input type="file" id="audio" name="audio" accept=".wav,audio/wav" required>
  <button type="submit">처리하기</button>
</form>
<p>지난 결과는 <code>/voice-mail/{thread_id}</code> 주소로 다시 볼 수 있습니다.
   진행 상황을 보면서 처리하려면 <a href="/live">실시간 화면</a>을 쓰세요.</p>
{% endblock %}
```

### 9. `src/main.py` — 전체 교체

```py
from contextlib import asynccontextmanager
from fastapi import FastAPI
from common.exception_handlers import register_exception_handlers
from common.config import get_settings
from common.logger import get_logger, setup_logging
from voice_mail.presentation.error_handlers import register_voice_mail_error_handlers
from voice_mail.presentation.routers.v1.router import router as voice_mail_router
from voice_mail.presentation.routers.web import router as web_router
from voice_mail.presentation.routers.ws import router as ws_router
from wiring import init_infrastructure, shutdown_infrastructure, wire_dependencies

setup_logging(get_settings().logging_mode)
logger = get_logger("main")


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("애플리케이션 시작: DB 풀과 테이블 준비")
    await init_infrastructure()
    yield
    logger.info("애플리케이션 종료: 리소스 해제")
    await shutdown_infrastructure()


app = FastAPI(title="음성 비즈니스 메일 에이전트", version="1.0.0", lifespan=lifespan)

register_exception_handlers(app)
register_voice_mail_error_handlers(app)
wire_dependencies(app)
app.include_router(voice_mail_router)
app.include_router(web_router)
app.include_router(ws_router)
```

### 10. `tests/test_stage13_stream.py` — 새 파일

`TestClient.websocket_connect`로 WebSocket을 연다. 점수 2 → 보완 → 4 순서로 진행 메시지가 오고, 승인 대기에서 `done`으로 끝나는지 본다.

```py
from fakes import FakeTranscriber, RecordingMailSender, ScriptedMailWriter
from fastapi import FastAPI
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver
from test_stage5_api import FACTS, BrokenTranscriber, make_wav
from voice_mail.application.service import VoiceMailApplicationService
from voice_mail.domain.mail import Contact, EmailAddress
from voice_mail.infrastructure.langgraph.engine import LangGraphVoiceMailEngine
from voice_mail.infrastructure.langgraph.nodes import VoiceMailNodes
from voice_mail.infrastructure.langgraph.workflow import build_workflow_graph
from voice_mail.infrastructure.memory.contact_repository import InMemoryContactRepository
from voice_mail.infrastructure.storage.local_audio_storage import LocalAudioStorage
from voice_mail.presentation.dependencies import provide_voice_mail_service
from voice_mail.presentation.routers.web import router as web_router
from voice_mail.presentation.routers.ws import router as ws_router


def make_client(tmp_path, scores=(2, 4), transcriber=None) -> TestClient:
    contacts = InMemoryContactRepository([Contact("김민수", EmailAddress("minsu@example.com"))])
    nodes = VoiceMailNodes(transcriber or FakeTranscriber("전사문"), ScriptedMailWriter(FACTS, list(scores)), contacts, RecordingMailSender())
    engine = LangGraphVoiceMailEngine(build_workflow_graph(nodes, require_approval=True), checkpointer_factory=InMemorySaver)
    service = VoiceMailApplicationService(engine, LocalAudioStorage(str(tmp_path)))
    app = FastAPI()
    app.dependency_overrides[provide_voice_mail_service] = lambda: service
    app.include_router(web_router)   # approval_url이 승인 화면 이름으로 주소를 만든다
    app.include_router(ws_router)
    return TestClient(app)


def collect(client, thread_id: str, data: bytes) -> list[dict]:
    messages = []
    with client.websocket_connect(f"/ws/voice-mail/{thread_id}") as ws:
        ws.send_bytes(data)
        while True:
            message = ws.receive_json()
            messages.append(message)
            if message["type"] in ("done", "error"):
                return messages


def test_progress_then_done(tmp_path):
    messages = collect(make_client(tmp_path), "ws-1", make_wav())

    nodes = [m["node"] for m in messages if m["type"] == "progress"]
    # 점수 2 → 보완 → 4 → 승인 준비. 승인 대기에서 멈추므로 send_email은 오지 않는다.
    assert nodes == ["process_audio", "sync_contacts", "critique_draft", "refine_draft", "critique_draft", "prepare_approval"]
    scores = [m["quality_score"] for m in messages if m.get("node") == "critique_draft"]
    assert scores == [2, 4]

    done = messages[-1]
    assert done["type"] == "done"
    assert done["result"]["status"] == "PENDING_APPROVAL"
    assert done["result"]["approval_url"].startswith("http://testserver/voice-mail/ws-1/approve?token=")
    assert "approval_token" not in done["result"]
    assert all("transcript" not in m for m in messages if m["type"] == "progress")


def test_bad_audio_sends_error(tmp_path):
    messages = collect(make_client(tmp_path), "ws-2", b"not a wav file")
    assert messages == [{"type": "error", "code": "UNSUPPORTED_AUDIO", "message": "WAV 파일만 받습니다."}]


def test_model_failure_mid_stream_sends_error(tmp_path):
    messages = collect(make_client(tmp_path, transcriber=BrokenTranscriber()), "ws-3", make_wav())
    assert messages[-1]["type"] == "error"
    assert messages[-1]["code"] == "MODEL_UNAVAILABLE"
```

## 확인하기

```powershell
uv run pytest
```

```text
49 passed
```

MCP 서버와 앱을 띄우고 `http://127.0.0.1:8000/live`에서 thread_id와 WAV를 넣고 "처리하기".

```text
1. 전사 + 사실 추출 + 초안 완료
2. 주소록 확인 완료
3. 검수 완료 · 점수 5
4. 승인 링크 준비 완료 · PENDING_APPROVAL
끝: PENDING_APPROVAL 결과 화면 열기
```

> 검증 기록: 검증 시점에 Gemini가 계속 503/504를 돌려줘서, 실제 서버(8000)에서는 오류 메시지(`MODEL_UNAVAILABLE`, 예외 종류 포함)가 화면에 뜨는 것까지 확인했다. 진행 표시는 **전사기만 고정 문장으로 바꾼 서버**(실제 Luna, 9단계 규칙, MCP 발송기 그대로)로 브라우저에서 확인했다. 위 4줄이 노드가 끝날 때마다 나타났고, 검수 줄은 모델 응답을 기다린 2초 뒤에 나왔다. WAV가 아닌 파일은 "오류 UNSUPPORTED_AUDIO: WAV 파일만 받습니다."가 떴다.

## 자주 막히는 곳

| 증상 | 원인 | 해결 |
| --- | --- | --- |
| 브라우저 콘솔에 WebSocket 연결 실패, 서버 로그에 `Unsupported upgrade request` | uvicorn에 WebSocket 라이브러리가 없음 | `uv add websockets` (설치돼 있는지 `uv pip list`로 확인) |
| 진행 메시지에 토큰이나 전사문이 보임 | 노드 결과(`update`)를 그대로 `send_json` | `ProgressEvent`로 골라 보내기 |
| `done`의 승인 링크가 `ws://…` | WebSocket에서 `url_for` | `approval_url`의 scheme 변환 확인 |
| 오류가 나면 연결만 끊기고 메시지가 없음 | 라우터에서 예외를 안 잡음 (WebSocket엔 예외 처리기가 안 붙는다) | `VoiceMailError`, `DomainError`를 잡아 `type: error`로 보내기 |
| 처리 도중 탭을 닫았더니 이력이 중간에서 끝남 | `WebSocketDisconnect`로 실행이 멈춤 | 정상 동작. 새 thread_id로 다시 처리 |
