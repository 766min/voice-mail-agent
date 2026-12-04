# 6단계. Jinja2 화면

> **완료 기준:** `uv run pytest`가 누적 19개 통과한다. 서버를 띄우고 브라우저에서 `http://127.0.0.1:8000/`에 들어가면 업로드 폼이 보인다. 처리하면 결과 화면(`/voice-mail/<thread_id>`)으로 넘어가 메일, 전사문, 실행 이력이 보인다. 잘못된 파일을 올리면 같은 폼 위에 빨간 오류가 뜬다.

## 이 단계의 문제

5단계 API는 curl이나 다른 프로그램은 쓸 수 있지만, 사람이 쓰기엔 불편하다. 이번 단계는 브라우저 화면을 붙인다. 지켜야 할 것은 세 가지다.

1. **화면이 로직을 다시 만들면 안 된다.** 검사, 저장, 실행은 5단계 응용 서비스를 그대로 부른다. 화면 라우터는 "보여 주기"만 한다.
2. **새로고침으로 같은 업로드가 두 번 가면 안 된다.** 폼 제출 후 결과를 바로 그리면, 사용자가 새로고침할 때 브라우저가 POST를 다시 보낸다.
3. **전사문에 HTML이 섞여도 안전해야 한다.** 녹음 내용은 사용자가 정한다. `<script>`가 그대로 화면에 들어가면 안 된다.

```mermaid
sequenceDiagram
    participant B as 브라우저
    participant W as web.py
    participant S as 응용 서비스
    B->>W: POST /voice-mail (thread_id, WAV)
    W->>S: process()
    alt 실패
        W-->>B: index.html + 오류 (415, 409 …)
    else 성공
        W-->>B: 303 → /voice-mail/{thread_id}
        B->>W: GET /voice-mail/{thread_id}
        W->>S: result() + history()
        W-->>B: result.html
    end
```

## 개념 노트

### 템플릿은 presentation 층의 일이다

교안: Ch5 [실습1](https://app.notion.com/p/aa1d7350d1928352826e018a6c4a0a53)의 `presentation/` 구조

- `presentation/routers/web.py`와 `presentation/templates/`를 새로 만든다. API 라우터(`v1/router.py`) 옆에 화면 라우터가 하나 더 생기는 것뿐이다.
- 두 라우터 모두 `provide_voice_mail_service`로 **같은 응용 서비스**를 받는다. 그래서 테스트에서 `dependency_overrides` 한 줄로 둘 다 가짜 엔진에 붙는다.
- 결과 화면용으로 응용 서비스에 `result(thread_id)`, 엔진 포트에 `latest(thread_id)`를 추가한다. 엔진은 `aget_state`로 마지막 상태를 읽어 `MailResult`로 바꾼다. 화면은 LangGraph 상태 딕셔너리를 모른다.

### `TemplateResponse(request, 이름, 값, status_code=)`

- FastAPI의 `Jinja2Templates`는 Starlette 것을 그대로 쓴다([FastAPI 템플릿 문서](https://fastapi.tiangolo.com/advanced/templates/)).
- 첫 인자가 `request`다. 예전 방식(`TemplateResponse(이름, {"request": request})`)은 설치된 starlette 1.10에서 지원하지 않는다(`starlette/templating.py`의 `TemplateResponse`).
- 오류 화면도 `status_code`를 맞춰 준다. 415 오류인데 200으로 답하면 브라우저 개발자 도구나 테스트가 실패를 알아채지 못한다. 번호는 5단계의 `HTTP_STATUS` 표를 그대로 쓴다.

### POST 뒤에는 303으로 결과 화면에 보낸다 (PRG 패턴)

- 폼을 받은 뒤 바로 HTML을 그리지 않고, `303 See Other`로 결과 주소를 알려 준다. 브라우저는 그 주소를 **GET**으로 다시 연다.
- 그러면 새로고침해도 GET만 다시 일어난다. 303은 "다음 요청은 GET으로 하라"는 뜻이다([MDN 303](https://developer.mozilla.org/en-US/docs/Web/HTTP/Status/303)).
- 결과 주소는 `request.url_for("result_page", thread_id=...)`로 만든다. 라우트에 붙인 `name="result_page"`를 찾아 주소를 만든다. 주소 모양이 바뀌어도 이 줄은 안 바뀐다.

### 자동 이스케이프

- `Jinja2Templates`는 `jinja2.select_autoescape()`로 환경을 만든다(설치 소스 `starlette/templating.py` 95행). `.html` 파일에서 `{{ 값 }}`의 `<`, `>`, `&`, `"`가 글자로 바뀐다([Jinja 자동 이스케이프](https://jinja.palletsprojects.com/en/stable/api/#autoescaping)).
- 그래서 전사문에 `<script>`가 있어도 실행되지 않는다. `| safe` 필터는 이 보호를 끄므로 쓰지 않는다.

### 상속 템플릿

- `base.html`에 머리말, 스타일, 제목을 두고 `{% block content %}`를 비워 둔다. `index.html`, `result.html`은 `{% extends "base.html" %}`로 그 칸만 채운다([Jinja 템플릿 상속](https://jinja.palletsprojects.com/en/stable/templates/#template-inheritance)).
- 아직 결과가 덜 나온 스레드(예: `NEEDS_CONTACT`로 멈춘 것)는 점수, 제목이 `None`이다. 템플릿에서 `or "-"`로 빈칸을 채운다.

## 코드

### 1. `src/voice_mail/domain/service/workflow_service.py` — 전체 교체

포트 맨 아래에 `latest`가 추가됐다.

```py
from dataclasses import dataclass
from typing import Protocol, runtime_checkable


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


@dataclass(frozen=True)
class HistoryEntry:
    step: int
    next_nodes: tuple[str, ...]
    status: str | None
    quality_score: int | None
    created_at: str | None


@runtime_checkable
class VoiceMailWorkflow(Protocol):
    """워크플로 엔진 포트. 응용 서비스는 LangGraph를 모르고 이 약속만 안다."""

    async def exists(self, thread_id: str) -> bool: ...

    async def run(self, thread_id: str, audio_path: str) -> MailResult: ...

    async def history(self, thread_id: str) -> list[HistoryEntry]: ...

    async def latest(self, thread_id: str) -> MailResult | None: ...
```

### 2. `src/voice_mail/infrastructure/langgraph/engine.py` — 전체 교체

`latest` 메서드가 추가됐다.

```py
from collections.abc import Callable
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import StateGraph
from voice_mail.domain.service.workflow_service import HistoryEntry, MailResult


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
    )


class LangGraphVoiceMailEngine:
    """VoiceMailWorkflow 포트의 LangGraph 구현.

    풀은 앱이 시작된 뒤(lifespan)에 열리므로, 체크포인터와 compile은 처음 쓸 때 한 번만 한다.
    """

    def __init__(self, builder: StateGraph, checkpointer_factory: Callable[[], BaseCheckpointSaver]):
        self._builder = builder
        self._checkpointer_factory = checkpointer_factory
        self._app = None

    def _graph(self):
        if self._app is None:
            self._app = self._builder.compile(checkpointer=self._checkpointer_factory())
        return self._app

    @staticmethod
    def _config(thread_id: str) -> dict:
        return {"configurable": {"thread_id": thread_id}}

    async def exists(self, thread_id: str) -> bool:
        snapshot = await self._graph().aget_state(self._config(thread_id))
        return snapshot.created_at is not None  # 저장된 체크포인트가 없으면 None

    async def run(self, thread_id: str, audio_path: str) -> MailResult:
        start = {"thread_id": thread_id, "audio_path": audio_path, "iteration_count": 0}
        values = await self._graph().ainvoke(start, self._config(thread_id))
        return to_result(thread_id, values)

    async def latest(self, thread_id: str) -> MailResult | None:
        snapshot = await self._graph().aget_state(self._config(thread_id))
        if snapshot.created_at is None:
            return None
        return to_result(thread_id, snapshot.values)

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

`result` 메서드가 추가됐다.

```py
from voice_mail.domain.audio import check_thread_id, check_wav
from voice_mail.domain.errors import DuplicateThread, ThreadNotFound
from voice_mail.domain.service.ports import AudioStorage
from voice_mail.domain.service.workflow_service import HistoryEntry, MailResult, VoiceMailWorkflow


class VoiceMailApplicationService:
    """유스케이스 순서만 안다: 검사 → 저장 → 그래프 실행. FastAPI도 LangGraph도 모른다."""

    def __init__(self, workflow: VoiceMailWorkflow, storage: AudioStorage):
        self._workflow = workflow
        self._storage = storage

    async def process(self, thread_id: str, audio: bytes) -> MailResult:
        check_thread_id(thread_id)
        check_wav(audio)
        if await self._workflow.exists(thread_id):
            raise DuplicateThread(f"이미 사용한 thread_id입니다: {thread_id}")
        path = await self._storage.save(thread_id, audio)
        return await self._workflow.run(thread_id, path)

    async def result(self, thread_id: str) -> MailResult:
        check_thread_id(thread_id)
        latest = await self._workflow.latest(thread_id)
        if latest is None:
            raise ThreadNotFound(f"실행 이력이 없습니다: {thread_id}")
        return latest

    async def history(self, thread_id: str) -> list[HistoryEntry]:
        check_thread_id(thread_id)
        entries = await self._workflow.history(thread_id)
        if not entries:
            raise ThreadNotFound(f"실행 이력이 없습니다: {thread_id}")
        return entries
```

### 4. `src/voice_mail/presentation/templates/base.html` — 새 파일

```html
<!doctype html>
<html lang="ko">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{% block title %}음성 메일 에이전트{% endblock %}</title>
  <style>
    body { font-family: system-ui, sans-serif; max-width: 760px; margin: 2rem auto; padding: 0 1rem; line-height: 1.6; }
    form, .card { border: 1px solid #ddd; border-radius: 8px; padding: 1rem; margin-bottom: 1rem; }
    label { display: block; margin: .5rem 0 .2rem; font-weight: 600; }
    input[type=text], textarea { width: 100%; padding: .4rem; box-sizing: border-box; }
    button { margin-top: .8rem; padding: .5rem 1rem; }
    .error { background: #fde8e8; border: 1px solid #f5a3a3; padding: .7rem; border-radius: 6px; }
    .badge { display: inline-block; padding: .1rem .5rem; border-radius: 4px; background: #eef; font-weight: 600; }
    pre { white-space: pre-wrap; background: #f7f7f7; padding: .7rem; border-radius: 6px; }
    table { width: 100%; border-collapse: collapse; }
    th, td { border-bottom: 1px solid #eee; padding: .3rem; text-align: left; font-size: .9rem; }
  </style>
</head>
<body>
  <h1><a href="/">음성 메일 에이전트</a></h1>
  {% block content %}{% endblock %}
</body>
</html>
```

### 5. `src/voice_mail/presentation/templates/index.html` — 새 파일

`enctype="multipart/form-data"`가 없으면 파일이 전송되지 않는다.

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
<p>지난 결과는 <code>/voice-mail/{thread_id}</code> 주소로 다시 볼 수 있습니다.</p>
{% endblock %}
```

### 6. `src/voice_mail/presentation/templates/result.html` — 새 파일

```html
{% extends "base.html" %}
{% block title %}{{ r.thread_id }} 결과{% endblock %}
{% block content %}
<div class="card">
  <p><span class="badge">{{ r.status or "처리 중 멈춤" }}</span> thread_id: {{ r.thread_id }}</p>
  <p>받는 사람: {{ r.recipient_name or "-" }} &lt;{{ r.recipient_email or "이메일 모름" }}&gt; ({{ r.contact_action or "-" }})</p>
  <p>검수 점수: {{ r.quality_score if r.quality_score is not none else "-" }} · 보완 {{ r.iteration_count }}회
     {% if r.quality_passed is false %}· 합격선 미달로 발송됨{% endif %}</p>
</div>
<h2>메일</h2>
<div class="card">
  <p><strong>{{ r.subject or "-" }}</strong></p>
  <pre>{{ r.body or "" }}</pre>
</div>
<h2>전사문</h2>
<pre>{{ r.transcript or "" }}</pre>
<h2>실행 이력 (최신순)</h2>
<table>
  <tr><th>step</th><th>다음 노드</th><th>상태</th><th>점수</th><th>시각</th></tr>
  {% for h in history %}
  <tr>
    <td>{{ h.step }}</td>
    <td>{{ h.next_nodes | join(", ") or "끝" }}</td>
    <td>{{ h.status or "" }}</td>
    <td>{{ h.quality_score if h.quality_score is not none else "" }}</td>
    <td>{{ h.created_at }}</td>
  </tr>
  {% endfor %}
</table>
{% endblock %}
```

### 7. `src/voice_mail/presentation/routers/web.py` — 새 파일

```py
from pathlib import Path
from typing import Annotated
from fastapi import APIRouter, Depends, File, Form, Request, UploadFile, status
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from voice_mail.application.service import VoiceMailApplicationService
from voice_mail.domain.audio import MAX_AUDIO_BYTES
from voice_mail.domain.errors import VoiceMailError
from voice_mail.presentation.dependencies import provide_voice_mail_service
from voice_mail.presentation.error_handlers import HTTP_STATUS

# Jinja2Templates는 .html 파일을 자동 이스케이프한다. 전사문에 <script>가 있어도 글자로 보인다.
templates = Jinja2Templates(directory=Path(__file__).resolve().parent.parent / "templates")
router = APIRouter(tags=["Voice Mail Web"])
Service = Annotated[VoiceMailApplicationService, Depends(provide_voice_mail_service)]


def error_page(request: Request, exc: VoiceMailError, **context):
    return templates.TemplateResponse(
        request, "index.html", {"error": str(exc), **context},
        status_code=HTTP_STATUS.get(exc.code, status.HTTP_400_BAD_REQUEST),
    )


@router.get("/")
async def index(request: Request):
    return templates.TemplateResponse(request, "index.html")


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
    # POST 뒤에는 결과 화면으로 보낸다(303). 새로고침해도 업로드가 다시 일어나지 않는다.
    return RedirectResponse(request.url_for("result_page", thread_id=thread_id), status_code=status.HTTP_303_SEE_OTHER)


@router.get("/voice-mail/{thread_id}", name="result_page")
async def result_page(request: Request, thread_id: str, service: Service):
    try:
        result = await service.result(thread_id)
        history = await service.history(thread_id)
    except VoiceMailError as exc:
        return error_page(request, exc)
    return templates.TemplateResponse(request, "result.html", {"r": result, "history": history})
```

### 8. `src/main.py` — 전체 교체

`web_router`를 붙였다.

```py
from contextlib import asynccontextmanager
from fastapi import FastAPI
from common.exception_handlers import register_exception_handlers
from common.config import get_settings
from common.logger import get_logger, setup_logging
from voice_mail.presentation.error_handlers import register_voice_mail_error_handlers
from voice_mail.presentation.routers.v1.router import router as voice_mail_router
from voice_mail.presentation.routers.web import router as web_router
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
```

### 9. `tests/test_stage6_web.py` — 새 파일

5단계 테스트의 `make_client`를 재사용하고 화면 라우터만 더 붙인다. `follow_redirects=False`로 303 자체를 확인한다.

```py
from test_stage5_api import make_client, make_wav
from voice_mail.presentation.routers.web import router as web_router


def web_client(tmp_path):
    client = make_client(tmp_path)
    client.app.include_router(web_router)
    return client


def test_form_submit_redirects_to_result_page(tmp_path):
    client = web_client(tmp_path)

    res = client.post(
        "/voice-mail",
        data={"thread_id": "web-1"},
        files={"audio": ("memo.wav", make_wav(), "audio/wav")},
        follow_redirects=False,
    )
    assert res.status_code == 303
    assert res.headers["location"].endswith("/voice-mail/web-1")

    page = client.get("/voice-mail/web-1")
    assert page.status_code == 200
    assert "SENT" in page.text
    assert "minsu@example.com" in page.text
    assert "실행 이력" in page.text


def test_errors_render_on_the_form_page(tmp_path):
    client = web_client(tmp_path)

    bad = client.post("/voice-mail", data={"thread_id": "web-mp3"}, files={"audio": ("a.mp3", b"ID3\x04" + b"\x00" * 20, "audio/mpeg")})
    assert bad.status_code == 415
    assert "WAV 파일만 받습니다." in bad.text
    assert 'value="web-mp3"' in bad.text   # 입력한 thread_id가 다시 채워진다

    missing = client.get("/voice-mail/nobody")
    assert missing.status_code == 404
    assert "실행 이력이 없습니다" in missing.text
```

## 확인하기

```powershell
uv run pytest
```

```text
19 passed
```

```powershell
uv run uvicorn main:app --app-dir src --host 127.0.0.1 --port 8000 --loop asyncio:SelectorEventLoop
```

브라우저에서 확인한다.

| 주소 | 보이는 것 |
| --- | --- |
| `http://127.0.0.1:8000/` | thread_id 입력칸, 파일 선택, "처리하기" 버튼 |
| WAV를 골라 처리 | 주소가 `/voice-mail/<thread_id>`로 바뀌고 상태 배지, 받는 사람, 메일, 전사문, 실행 이력 표가 보인다 |
| 같은 thread_id로 다시 처리 | 폼 위에 "이미 사용한 thread_id입니다" 오류 (409) |
| mp3를 골라 처리 | "WAV 파일만 받습니다." (415) |
| `http://127.0.0.1:8000/voice-mail/nobody` | "실행 이력이 없습니다: nobody" (404) |

검증할 때 4단계에서 만든 `NEEDS_CONTACT` 스레드를 열면 배지 `NEEDS_CONTACT`, "박서연 <이메일 모름> (UNRESOLVED)", 점수 `-`가 보였다.

## 자주 막히는 곳

| 증상 | 원인 | 해결 |
| --- | --- | --- |
| `TemplateNotFound: index.html` | `directory`가 실행 위치 기준 상대 경로 | `Path(__file__).resolve().parent.parent / "templates"`처럼 파일 기준으로 |
| 업로드했는데 422 `audio` 누락 | `<form>`에 `enctype="multipart/form-data"` 없음 | 폼 태그에 추가 |
| `url_for`에서 `NoMatchFound` | 라우트에 `name="result_page"`가 없거나 인자 이름이 다름 | 데코레이터의 `name`과 `thread_id=` 확인 |
| 새로고침하면 "이미 사용한 thread_id" | POST 응답에서 바로 HTML을 그림 | 303 `RedirectResponse`로 결과 주소에 보내기 |
| 오류 화면인데 테스트에서 200 | `TemplateResponse`에 `status_code` 빠짐 | `HTTP_STATUS.get(exc.code, 400)` 전달 |
