# 7단계. MCP: 발송 도구와 외부 클라이언트용 도구

> **완료 기준:** 앱 `uv run pytest`가 누적 22개, `mcp-server`의 `uv run pytest`가 4개 통과한다. MCP 서버(8001)와 앱(8000)을 띄운 뒤 메일이 발송되면 `mcp-server/logs/sent_mail.jsonl`에 한 줄이 쌓인다. `scripts/try_client.py`로 MCP 도구만 써서 음성 메일을 처리하고 이력을 볼 수 있다.

## 이 단계의 문제

1. **발송이 앱 안에 묶여 있다.** 지금 `LoggingMailSender`는 앱 프로세스 안에서 로그만 찍는다. 과제는 MCP가 필수다. 발송을 별도 서버의 **도구**로 빼서, 나중에 진짜 메일 서버로 바꿀 때 앱을 건드리지 않게 한다.
2. **다른 AI 에이전트가 이 서비스를 쓸 방법이 없다.** Claude Desktop 같은 MCP 클라이언트는 REST API를 직접 부르지 않고 MCP 도구를 부른다. 음성 메일 처리와 이력 조회도 도구로 열어 준다.
3. **새로 생기는 실패 지점.** MCP 서버가 꺼져 있으면 발송이 실패한다. 이것도 5단계처럼 도메인 오류 하나로 정리해 502로 답한다.

```mermaid
flowchart LR
    subgraph app["앱 :8000 (루트 uv 프로젝트)"]
        G[send_email 노드] --> P[[MailSender 포트]]
        M[McpMailSender] -. 구현 .-> P
        API["/v1/voice-mail/*"]
    end
    subgraph mcp["mcp-server :8001 (별도 uv 프로젝트)"]
        T1[send_email 도구] --> LOG[(logs/sent_mail.jsonl)]
        T2[process_voice_mail 도구]
        T3[get_voice_mail_history 도구]
    end
    M -->|MCP http| T1
    C[외부 MCP 클라이언트] -->|MCP http| T2
    C -->|MCP http| T3
    T2 -->|httpx| API
    T3 -->|httpx| API
```

## 개념 노트

### MCP 서버는 "도구 목록 + 실행"을 표준 형식으로 여는 서버다

교안: [실습 공통 FastMCP](https://app.notion.com/p/656d7350d1928284937e81488a171459), Ch5 [실습1](https://app.notion.com/p/aa1d7350d1928352826e018a6c4a0a53)의 `remote_mcp.py`

- 교안과 같은 구조로 만든다. 별도 uv 프로젝트, `FastMCP("이름")` 인스턴스, 도메인별 `register_*_tools(mcp)` 함수, 그 안에서 `@mcp.tool()`.
- FastMCP는 함수의 **타입 힌트로 입력 스키마**를, **docstring으로 도구 설명**을 만든다. MCP 클라이언트(LLM)는 이 설명을 읽고 언제 도구를 쓸지 고른다. 그래서 docstring을 "무엇을 받아 무엇을 돌려주는지" 위주로 쓴다.
- 도구 함수도 `async def`로 쓴다. 파일 쓰기처럼 블로킹인 일은 `asyncio.to_thread`로 넘긴다(2단계 비동기 노트와 같은 이유).

### 전송 방식: 교안은 SSE, 여기서는 Streamable HTTP

- 교안 공통 서버는 `mcp.run(transport="sse")`다. FastMCP 공식 문서는 새 프로젝트에 HTTP 전송을 권한다([Running Your Server](https://gofastmcp.com/deployment/running-server)). 그래서 `transport="http"`를 쓴다.
- 주소 끝은 `/mcp`다. 설치된 fastmcp 4.2.6의 기본값이 `streamable_http_path = "/mcp"`다(`fastmcp/settings.py`).
- 클라이언트 쪽도 바뀐다. 교안은 `mcp` 패키지의 `sse_client` + `ClientSession`을 직접 쓴다. 여기서는 `fastmcp.Client(주소)` 한 줄이다. 주소가 `/sse`로 끝나지 않으면 Streamable HTTP로 연결한다(`fastmcp/client/transports/inference.py`의 `infer_transport` 설명).
- SSE로 돌리고 싶으면 서버는 `transport="sse"`, 클라이언트 주소는 `http://127.0.0.1:8001/sse`로 바꾸면 된다.

### 앱 쪽은 포트 하나만 갈아 끼운다

- 1단계부터 노드는 `MailSender` 포트만 안다. 그래서 7단계에서 바뀌는 앱 코드는 **새 어댑터 `McpMailSender` 하나와 wiring 한 줄**이다. 그래프, 노드, 응용 서비스, 테스트는 그대로다.
- `McpMailSender`는 연결 실패, 도구 오류, 시간 초과를 모두 `MailSendFailed`로 바꿔 던진다. presentation은 이걸 502 `MAIL_SEND_FAILED`로 답한다. 5단계의 `ModelUnavailable`과 같은 방식이다.
- 발송 실패도 모델 실패처럼 체크포인트가 `send_email` 직전에 멈춰 남는다. 이력 API로 어디서 멈췄는지 볼 수 있다.

### 도구 오류는 `ToolError`로 던진다

- 도구 안에서 `fastmcp.exceptions.ToolError("이유")`를 던지면 클라이언트는 `is_error=True`인 결과를 받는다. `Client.call_tool`은 기본(`raise_on_error=True`)으로 다시 `ToolError`를 던진다(`fastmcp/client/mixins/tools.py`).
- `process_voice_mail` 도구는 API가 실패로 답하면 `"415 UNSUPPORTED_AUDIO: WAV 파일만 받습니다."`처럼 **API의 오류 코드를 그대로** 넣어 던진다. MCP 클라이언트(LLM)가 실패 이유를 읽고 다음 행동을 고를 수 있다.

### `process_voice_mail`은 MCP 서버 PC의 파일을 읽는다 (신뢰 경계)

- MCP 도구 인자는 JSON이라 파일 자체를 보내기 어렵다. 그래서 **MCP 서버가 있는 PC의 WAV 경로**를 받는다. 이 프로젝트는 모두 한 PC에서 돌기 때문에 이렇게 한다.
- 대신 도구를 부르는 쪽(LLM)이 아무 경로나 넘길 수 있다. 그래서 `.wav`로 끝나는 경로만 열고, 앞 5 MiB + 1바이트만 읽는다. WAV 머리글 검사와 크기 판단은 5단계 API가 그대로 한다.

### 테스트는 네트워크 없이: `Client(FastMCP 객체)`

- `fastmcp.Client`에 주소 대신 `FastMCP` 객체를 넘기면 같은 프로세스 안에서 메모리로 연결한다(`infer_transport` 설명: "FastMCP or SDKServer: Creates an in-memory FastMCPTransport").
- 그래서 앱 테스트는 `send_email` 도구 하나만 가진 가짜 MCP 서버를 만들어 `McpMailSender`에 넘긴다. `mcp-server` 테스트는 실제 `server.mcp`를 바로 넘긴다.

### 모델 호출에 시간 제한을 둔다 (검증 중 발견, 교안에 없는 내용)

- MCP로 처리 요청을 보내는 확인 중에 Gemini가 `503`(과부하)을 돌려준 뒤 다시 시도한 요청이 **6분 넘게 응답 없이 멈춰** 있었다. 설치된 `langchain-google-genai` 4.5.4의 `timeout` 기본값은 `None`(무한정 대기)이고 `max_retries` 기본값은 6이다(`langchain_google_genai/_common.py`).
- 0단계 `common/llm.py`가 이미 두 모델 모두에 `timeout=settings.llm_timeout_seconds`(60초), `max_retries=settings.llm_max_retries`(2회)를 넘긴다. 그래서 이 단계에서 llm 파일은 바꾸지 않는다. openai 클라이언트 기본 timeout은 600초다(`openai/_constants.py`).
- 고친 뒤 같은 상황에서 약 1분 만에 502 `MODEL_UNAVAILABLE`이 돌아왔다. 그런데 시간 초과 예외는 메시지가 빈 문자열이라 오류 메시지가 "전사 모델 호출 실패: "로 끝났다. 그래서 두 LLM 어댑터에서 `{exc}`를 `{exc!r}`로 바꿔 예외 종류가 보이게 했다.

## 코드

### 1. MCP 서버 프로젝트 만들기

루트(`voice-mail-agent/`)에서 실행한다.

```powershell
uv init mcp-server --python 3.13 --bare
```

```powershell
cd mcp-server
```

```powershell
uv add fastmcp httpx python-dotenv
```

```powershell
uv add --dev pytest pytest-asyncio
```

```powershell
mkdir src\tools, tests, scripts
```

### 2. `mcp-server/pyproject.toml` — 전체 교체

`uv add`가 만든 내용 아래에 pytest 설정만 붙였다.

```toml
[project]
name = "mcp-server"
version = "0.1.0"
requires-python = ">=3.13"
dependencies = [
    "fastmcp>=4.2.6",
    "httpx>=0.29.0",
    "python-dotenv>=1.2.4",
]

[dependency-groups]
dev = [
    "pytest>=9.2.0",
    "pytest-asyncio>=1.5.0",
]

[tool.pytest.ini_options]
pythonpath = ["src"]
testpaths = ["tests"]
asyncio_mode = "auto"
asyncio_default_fixture_loop_scope = "function"
```

### 3. `mcp-server/src/tools/mail.py` — 새 파일

```py
import asyncio
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from fastmcp import FastMCP


def _append_line(path: Path, line: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def register_mail_tools(mcp: FastMCP) -> None:
    """메일 발송 도구를 등록합니다."""

    @mcp.tool()
    async def send_email(thread_id: str, to: str, subject: str, body: str) -> dict:
        """메일을 실제로 보내지 않고 발송 기록 파일에 한 줄 남긴 뒤 모의 발송 결과를 돌려줍니다."""
        record = {
            "thread_id": thread_id,
            "to": to,
            "subject": subject,
            "body": body,
            "sent_at": datetime.now(timezone.utc).isoformat(),
        }
        log_path = Path(os.getenv("SENT_MAIL_LOG", "logs/sent_mail.jsonl"))
        # 파일 쓰기는 블로킹이라 스레드로 넘긴다. 이벤트 루프는 다른 요청을 계속 받는다.
        await asyncio.to_thread(_append_line, log_path, json.dumps(record, ensure_ascii=False))
        print(f"[모의 발송] thread={thread_id} to={to} subject={subject}", flush=True)
        return {"status": "simulated_sent", "message_id": f"simulated_sent:{thread_id}"}
```

### 4. `mcp-server/src/tools/voice_mail.py` — 새 파일

`quote(thread_id, safe="")`는 `thread_id`에 `/`가 섞여도 URL 경로가 바뀌지 않게 한다. 형식 검사는 API가 한다.

```py
import asyncio
import os
from pathlib import Path
from urllib.parse import quote
import httpx
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError

MAX_AUDIO_BYTES = 5 * 1024 * 1024


def _read_head(path: Path) -> bytes:
    # 한도보다 1바이트만 더 읽는다. 크기 판단은 API가 한다.
    with path.open("rb") as f:
        return f.read(MAX_AUDIO_BYTES + 1)


async def _call_api(method: str, path: str, **kwargs) -> dict | list:
    base_url = os.getenv("VOICE_MAIL_API_URL", "http://127.0.0.1:8000")
    try:
        # 전사·추출·검수가 모두 끝나야 응답이 오므로 시간 제한을 넉넉히 둔다.
        async with httpx.AsyncClient(base_url=base_url, timeout=300) as client:
            res = await client.request(method, path, **kwargs)
    except httpx.HTTPError as exc:
        raise ToolError(f"음성 메일 API에 연결하지 못했습니다: {exc!r}") from exc
    body = res.json()
    if not body.get("success"):
        # API의 오류 코드를 그대로 전한다. MCP 클라이언트는 is_error로 받는다.
        raise ToolError(f"{res.status_code} {body.get('code')}: {body.get('message')}")
    return body["data"]


def register_voice_mail_tools(mcp: FastMCP) -> None:
    """외부 MCP 클라이언트가 음성 메일 API를 쓰는 도구를 등록합니다."""

    @mcp.tool()
    async def process_voice_mail(thread_id: str, wav_path: str) -> dict:
        """MCP 서버 PC에 있는 WAV 파일로 음성 메일을 처리하고 결과(상태, 받는 사람, 제목, 본문, 점수)를 돌려줍니다."""
        path = Path(wav_path)
        # 이 도구는 MCP 서버 PC의 파일을 읽는다. .wav 파일만 열어 다른 파일이 API로 나가지 않게 한다.
        if path.suffix.lower() != ".wav":
            raise ToolError(f"WAV 파일 경로만 받습니다: {wav_path}")
        if not path.is_file():
            raise ToolError(f"파일이 없습니다: {wav_path}")
        data = await asyncio.to_thread(_read_head, path)
        return await _call_api(
            "POST",
            "/v1/voice-mail/process",
            data={"thread_id": thread_id},
            files={"audio": (path.name, data, "audio/wav")},
        )

    @mcp.tool()
    async def get_voice_mail_history(thread_id: str) -> list[dict]:
        """thread_id의 실행 이력을 최신순으로 돌려줍니다."""
        return await _call_api("GET", f"/v1/voice-mail/{quote(thread_id, safe='')}/history")
```

### 5. `mcp-server/src/tools/__init__.py` — 새 파일

```py
from fastmcp import FastMCP
from tools.mail import register_mail_tools
from tools.voice_mail import register_voice_mail_tools


def register_all_tools(mcp: FastMCP) -> None:
    """모든 도구를 FastMCP 인스턴스에 등록합니다."""
    register_mail_tools(mcp)
    register_voice_mail_tools(mcp)
```

### 6. `mcp-server/src/server.py` — 새 파일

```py
import os
from dotenv import load_dotenv
from fastmcp import FastMCP
from tools import register_all_tools

load_dotenv()

mcp = FastMCP("VoiceMailMCPServer")
register_all_tools(mcp)

if __name__ == "__main__":
    # Streamable HTTP. 주소는 http://127.0.0.1:8001/mcp (기본 경로 /mcp)
    mcp.run(
        transport="http",
        host=os.getenv("MCP_HOST", "127.0.0.1"),
        port=int(os.getenv("MCP_PORT", "8001")),
    )
```

### 7. `mcp-server/tests/test_tools.py` — 새 파일

```py
import json
import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError
from server import mcp


async def test_send_email_writes_log(tmp_path, monkeypatch):
    log = tmp_path / "sent.jsonl"
    monkeypatch.setenv("SENT_MAIL_LOG", str(log))

    async with Client(mcp) as client:   # FastMCP 객체를 넘기면 네트워크 없이 연결된다
        result = await client.call_tool("send_email", {"thread_id": "t1", "to": "a@example.com", "subject": "제목", "body": "본문"})

    assert result.data == {"status": "simulated_sent", "message_id": "simulated_sent:t1"}
    record = json.loads(log.read_text(encoding="utf-8"))
    assert record["to"] == "a@example.com"
    assert record["subject"] == "제목"


async def test_tools_are_listed():
    async with Client(mcp) as client:
        names = {tool.name for tool in await client.list_tools()}
    assert names == {"send_email", "process_voice_mail", "get_voice_mail_history"}


async def test_missing_wav_is_tool_error(tmp_path):
    async with Client(mcp) as client:
        with pytest.raises(ToolError, match="파일이 없습니다"):
            await client.call_tool("process_voice_mail", {"thread_id": "t2", "wav_path": str(tmp_path / "none.wav")})


async def test_non_wav_path_is_refused(tmp_path):
    other = tmp_path / "secret.txt"
    other.write_text("x")
    async with Client(mcp) as client:
        with pytest.raises(ToolError, match="WAV 파일 경로만"):
            await client.call_tool("process_voice_mail", {"thread_id": "t3", "wav_path": str(other)})
```

### 8. `mcp-server/scripts/try_client.py` — 새 파일

외부 MCP 클라이언트를 흉내 내는 스크립트다. MCP 도구만 써서 처리하고 이력을 본다.

```py
"""외부 MCP 클라이언트 흉내: 도구 목록 → 음성 메일 처리 → 이력 조회"""
import asyncio
import json
import sys
from fastmcp import Client

SERVER_URL = "http://127.0.0.1:8001/mcp"


async def main(thread_id: str, wav_path: str) -> None:
    async with Client(SERVER_URL) as client:
        print("도구:", [tool.name for tool in await client.list_tools()])

        result = await client.call_tool("process_voice_mail", {"thread_id": thread_id, "wav_path": wav_path})
        print("처리 결과:", json.dumps(result.data, ensure_ascii=False, indent=2))

        history = await client.call_tool("get_voice_mail_history", {"thread_id": thread_id})
        for entry in history.data:
            print(entry["step"], entry["next_nodes"], entry["status"], entry["quality_score"])


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1], sys.argv[2]))
```

여기부터는 다시 루트 프로젝트(앱)다.

### 9. `src/voice_mail/domain/errors.py` — 전체 교체

맨 아래에 `MailSendFailed`가 추가됐다.

```py
"""유스케이스가 실패하는 이유. HTTP를 모르고 code 문자열만 갖는다. HTTP 상태로 바꾸는 일은 presentation이 한다."""


class VoiceMailError(Exception):
    code = "VOICE_MAIL_ERROR"


class InvalidThreadId(VoiceMailError):
    code = "INVALID_THREAD_ID"


class ThreadNotFound(VoiceMailError):
    code = "THREAD_NOT_FOUND"


class DuplicateThread(VoiceMailError):
    code = "DUPLICATE_THREAD"


class AudioTooLarge(VoiceMailError):
    code = "AUDIO_TOO_LARGE"


class UnsupportedAudio(VoiceMailError):
    code = "UNSUPPORTED_AUDIO"


class ModelUnavailable(VoiceMailError):
    """모델 호출 실패. LLM 어댑터가 공급자별 예외를 이것으로 바꿔 던진다."""
    code = "MODEL_UNAVAILABLE"


class MailSendFailed(VoiceMailError):
    """발송 실패. 발송 어댑터가 MCP 연결·도구 오류를 이것으로 바꿔 던진다."""
    code = "MAIL_SEND_FAILED"
```

### 10. `src/voice_mail/domain/service/ports.py` — 전체 교체

`MailSender` 설명 한 줄만 바뀌었다.

```py
from typing import Protocol, runtime_checkable
from voice_mail.domain.mail import Contact, DraftReview, EmailAddress, EmailDraft, MailFacts

@runtime_checkable
class AudioTranscriber(Protocol):
    """음성 파일을 한국어 전사문으로 바꾸는 포트"""
    async def transcribe(self, audio_path: str) -> str: ...

@runtime_checkable
class MailWriter(Protocol):
    """전사문에서 사실을 뽑고, 초안을 쓰고, 검수·보완하는 포트"""
    async def extract(self, transcript: str) -> tuple[MailFacts, EmailDraft]: ...

    async def critique(self, facts: MailFacts, draft: EmailDraft) -> DraftReview: ...

    async def refine(self, facts: MailFacts, draft: EmailDraft, review: DraftReview) -> EmailDraft: ...

@runtime_checkable
class ContactRepository(Protocol):
    """주소록 저장소 포트"""
    async def find_by_name(self, name: str) -> list[Contact]: ...

    async def add(self, contact: Contact) -> None: ...

    async def change_email(self, name: str, email: EmailAddress) -> None: ...

@runtime_checkable
class MailSender(Protocol):
    """메일 발송 포트. 7단계부터 MCP send_email 도구가 구현한다."""
    async def send(self, thread_id: str, to: str, subject: str, body: str) -> str: ...

@runtime_checkable
class AudioStorage(Protocol):
    """업로드한 음성을 저장하고 그래프가 읽을 경로를 돌려주는 포트"""
    async def save(self, thread_id: str, data: bytes) -> str: ...
```

### 11. `src/voice_mail/infrastructure/mcp/mail_sender.py` — 새 파일

```py
from fastmcp import Client, FastMCP
from voice_mail.domain.errors import MailSendFailed


class McpMailSender:
    """FastMCP 서버의 send_email 도구로 발송하는 어댑터.

    server는 보통 "http://127.0.0.1:8001/mcp" 같은 주소다.
    테스트에서는 FastMCP 객체를 바로 넘겨 네트워크 없이 연결한다.
    """

    def __init__(self, server: str | FastMCP):
        self._server = server

    async def send(self, thread_id: str, to: str, subject: str, body: str) -> str:
        try:
            # 요청마다 연결한다. shortcut: 발송이 잦아지면 lifespan에서 연결을 한 번 열어 재사용
            async with Client(self._server) as client:
                result = await client.call_tool(
                    "send_email",
                    {"thread_id": thread_id, "to": to, "subject": subject, "body": body},
                )
        except Exception as exc:  # 연결 실패, 도구 오류(ToolError), 시간 초과
            raise MailSendFailed(f"MCP 발송 도구 호출 실패: {exc}") from exc
        return result.data["message_id"]
```

### 12. `src/voice_mail/presentation/error_handlers.py` — 전체 교체

`MAIL_SEND_FAILED: 502` 한 줄이 추가됐다.

```py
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
```

### 13. `src/wiring/voice_mail.py` — 전체 교체

`LoggingMailSender()` 자리에 `McpMailSender(settings.mcp_server_url)`이 들어갔다. `MCP_SERVER_URL`은 0단계 `.env`와 `config.py`(`mcp_server_url`)에 이미 있다.

```py
from fastapi import FastAPI
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from common.config import get_settings
from common.database import DatabaseManager
from common.llm import get_audio_llm, get_llm
from voice_mail.application.service import VoiceMailApplicationService
from voice_mail.infrastructure.langgraph.engine import LangGraphVoiceMailEngine
from voice_mail.infrastructure.langgraph.nodes import VoiceMailNodes
from voice_mail.infrastructure.langgraph.workflow import build_workflow_graph
from voice_mail.infrastructure.llm.audio_transcriber import LlmAudioTranscriber
from voice_mail.infrastructure.llm.mail_writer import LlmMailWriter
from voice_mail.infrastructure.mcp.mail_sender import McpMailSender
from voice_mail.infrastructure.postgres.contact_repository import PgContactRepository
from voice_mail.infrastructure.storage.local_audio_storage import LocalAudioStorage
from voice_mail.presentation.dependencies import provide_voice_mail_service

# 어댑터(플러그)를 만드는 곳은 여기 한 군데다.
settings = get_settings()
db_manager = DatabaseManager(settings)
contact_repository = PgContactRepository(db_manager)
nodes = VoiceMailNodes(
    transcriber=LlmAudioTranscriber(get_audio_llm()),
    writer=LlmMailWriter(get_llm()),
    contacts=contact_repository,
    sender=McpMailSender(settings.mcp_server_url),
)
engine = LangGraphVoiceMailEngine(
    build_workflow_graph(nodes),
    checkpointer_factory=lambda: AsyncPostgresSaver(db_manager.pool),
)
service = VoiceMailApplicationService(engine, LocalAudioStorage(settings.upload_dir))


def wire_voice_mail_dependencies(app: FastAPI) -> None:
    app.dependency_overrides[provide_voice_mail_service] = lambda: service
```

### 14. `src/voice_mail/infrastructure/llm/audio_transcriber.py` — 전체 교체

`{exc}` → `{exc!r}` 한 곳.

```py
import asyncio
import base64
from pathlib import Path
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage
from voice_mail.domain.errors import ModelUnavailable
from voice_mail.infrastructure.llm.prompts import TRANSCRIBE_PROMPT


class LlmAudioTranscriber:
    """AudioTranscriber 포트의 구현. 어떤 채팅 모델을 쓸지는 밖에서 주입받는다."""

    def __init__(self, llm: BaseChatModel):
        self._llm = llm

    async def transcribe(self, audio_path: str) -> str:
        # 파일 읽기는 이벤트 루프를 멈추는 동기 I/O라 스레드로 넘긴다.
        raw = await asyncio.to_thread(Path(audio_path).read_bytes)
        audio = base64.b64encode(raw).decode()
        # LangChain 표준 오디오 블록. 공급자 패키지가 각자의 형식(Gemini inline_data 등)으로 바꿔 보낸다.
        message = HumanMessage(content=[
            {"type": "text", "text": TRANSCRIBE_PROMPT},
            {"type": "audio", "base64": audio, "mime_type": "audio/wav"},
        ])
        try:
            response = await self._llm.ainvoke([message])
        except Exception as exc:  # 공급자마다 예외 종류가 달라 포트의 약속(ModelUnavailable)으로 바꾼다
            raise ModelUnavailable(f"전사 모델 호출 실패: {exc!r}") from exc
        return response.text.strip()
```

### 15. `src/voice_mail/infrastructure/llm/mail_writer.py` — 전체 교체

`_ask`의 `{exc}` → `{exc!r}` 한 곳.

```py
from langchain_core.language_models import BaseChatModel
from voice_mail.domain.errors import ModelUnavailable
from voice_mail.domain.mail import DraftReview, EmailDraft, MailFacts
from voice_mail.infrastructure.llm.prompts import CRITIQUE_SYSTEM, EXTRACT_SYSTEM, REFINE_SYSTEM
from voice_mail.infrastructure.llm.schemas import ExtractedMail, ReviewResult, RevisedDraft


def _facts_xml(facts: MailFacts) -> str:
    return (
        "<facts>\n"
        f"받는 사람: {facts.recipient_name or '없음'}\n"
        f"목적: {facts.purpose}\n"
        f"마감: {facts.deadline or '없음'}\n"
        "</facts>"
    )


def _draft_xml(draft: EmailDraft) -> str:
    return f"<draft>\n제목: {draft.subject}\n본문:\n{draft.body}\n</draft>"


async def _ask(runnable, messages):
    try:
        return await runnable.ainvoke(messages)
    except Exception as exc:  # 네트워크 오류, 한도 초과, 구조화 출력 검증 실패를 한 가지로 묶는다
        raise ModelUnavailable(f"텍스트 모델 호출 실패: {exc!r}") from exc


class LlmMailWriter:
    """MailWriter 포트의 구현. Pydantic 응답을 도메인 값 객체로 바꿔서 돌려준다."""

    def __init__(self, llm: BaseChatModel):
        self._extractor = llm.with_structured_output(ExtractedMail)
        self._critic = llm.with_structured_output(ReviewResult)
        self._reviser = llm.with_structured_output(RevisedDraft)

    async def extract(self, transcript: str) -> tuple[MailFacts, EmailDraft]:
        result: ExtractedMail = await _ask(self._extractor, [
            ("system", EXTRACT_SYSTEM),
            ("human", f"<memo>\n{transcript}\n</memo>"),
        ])
        facts = MailFacts(result.recipient_name, result.recipient_email, result.purpose, result.deadline)
        return facts, EmailDraft(result.subject, result.body)

    async def critique(self, facts: MailFacts, draft: EmailDraft) -> DraftReview:
        result: ReviewResult = await _ask(self._critic, [
            ("system", CRITIQUE_SYSTEM),
            ("human", f"{_facts_xml(facts)}\n{_draft_xml(draft)}"),
        ])
        return DraftReview(result.score, result.feedback)

    async def refine(self, facts: MailFacts, draft: EmailDraft, review: DraftReview) -> EmailDraft:
        result: RevisedDraft = await _ask(self._reviser, [
            ("system", REFINE_SYSTEM),
            ("human", f"{_facts_xml(facts)}\n{_draft_xml(draft)}\n<feedback>\n{review.feedback}\n</feedback>"),
        ])
        return EmailDraft(result.subject, result.body)
```

### 16. `tests/test_stage7_mcp.py` — 새 파일

```py
import pytest
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from voice_mail.domain.errors import MailSendFailed
from voice_mail.infrastructure.mcp.mail_sender import McpMailSender


def fake_mail_server(fail: bool = False) -> FastMCP:
    """mcp-server와 같은 이름·인자의 send_email 도구만 가진 시험용 서버"""
    mcp = FastMCP("FakeMailServer")
    sent: list[dict] = []

    @mcp.tool()
    async def send_email(thread_id: str, to: str, subject: str, body: str) -> dict:
        if fail:
            raise ToolError("발송 기록 실패")
        sent.append({"thread_id": thread_id, "to": to})
        return {"status": "simulated_sent", "message_id": f"simulated_sent:{thread_id}"}

    mcp.sent = sent
    return mcp


async def test_sender_calls_send_email_tool():
    server = fake_mail_server()
    sender = McpMailSender(server)

    result = await sender.send("t-mcp-1", "minsu@example.com", "제목", "본문")

    assert result == "simulated_sent:t-mcp-1"
    assert server.sent == [{"thread_id": "t-mcp-1", "to": "minsu@example.com"}]


async def test_tool_error_becomes_mail_send_failed():
    sender = McpMailSender(fake_mail_server(fail=True))

    with pytest.raises(MailSendFailed, match="발송 기록 실패"):
        await sender.send("t-mcp-2", "minsu@example.com", "제목", "본문")


async def test_unreachable_server_becomes_mail_send_failed():
    sender = McpMailSender("http://127.0.0.1:9/mcp")   # 아무도 듣지 않는 포트

    with pytest.raises(MailSendFailed):
        await sender.send("t-mcp-3", "minsu@example.com", "제목", "본문")
```

## 확인하기

### 테스트

```powershell
uv run pytest
```

```text
22 passed
```

`mcp-server` 폴더에서:

```powershell
uv run pytest
```

```text
4 passed
```

### 서버 두 개 띄우기

터미널 1 (`mcp-server` 폴더):

```powershell
uv run python src/server.py
```

```text
Starting MCP server 'VoiceMailMCPServer' with transport 'http' on http://127.0.0.1:8001/mcp
```

터미널 2 (루트):

```powershell
uv run uvicorn main:app --app-dir src --host 127.0.0.1 --port 8000 --loop asyncio:SelectorEventLoop
```

### 외부 클라이언트로 처리·이력 (터미널 3, `mcp-server` 폴더)

아래 출력은 모양 예시다. 점수와 step 번호는 실행마다 다르다.

```powershell
uv run python scripts/try_client.py mcp-1 C:\Users\<나>\Documents\voice-mail-agent\data\samples\memo1.wav
```

```text
도구: ['send_email', 'process_voice_mail', 'get_voice_mail_history']
처리 결과: { "status": "SENT", "recipient_email": "minsu.kim@example.com", ... }
4 [] SENT 5
...
```

그리고 `mcp-server/logs/sent_mail.jsonl` 마지막 줄에 이번 메일(받는 사람, 제목, 본문, 시각)이 쌓였는지 본다.

### 검증 때 실제로 본 것

| 확인 | 결과 |
| --- | --- |
| 그래프 → `McpMailSender` → 실행 중인 MCP 서버 | 고정 전사문 + 실제 Luna + PostgreSQL 주소록으로 실행. `SENT`, 점수 5, `simulated_sent:mcp-graph-…`, `sent_mail.jsonl`에 기록됨 |
| MCP `get_voice_mail_history` | 4단계 스레드의 이력 4개를 최신순으로 받음 |
| 없는 스레드 이력 | `is_error=True`, `404 THREAD_NOT_FOUND: 실행 이력이 없습니다: nobody` |
| WAV가 아닌 파일 | `415 UNSUPPORTED_AUDIO: WAV 파일만 받습니다.` |
| MCP `process_voice_mail` 정상 처리 | Gemini가 503/504(과부하)로 실패해 `502 MODEL_UNAVAILABLE`까지만 확인. 정상 처리 경로는 5단계 API에서 이미 확인한 것과 같은 코드다 |

## 자주 막히는 곳

| 증상 | 원인 | 해결 |
| --- | --- | --- |
| 처리 결과가 502 `MAIL_SEND_FAILED` | MCP 서버가 안 떠 있음 | 터미널 1에서 MCP 서버 먼저 띄우기 |
| 클라이언트가 404 또는 연결 직후 끊김 | 주소 끝 `/mcp` 빠짐 | `http://127.0.0.1:8001/mcp` |
| `ModuleNotFoundError: tools` | `mcp-server` 폴더가 아닌 곳에서 실행 | `mcp-server`에서 `uv run python src/server.py` |
| `process_voice_mail`이 `ReadTimeout` | 모델이 오래 걸리거나 멈춤 | 앱 로그 확인. `llm.py`의 시간 제한이 들어갔는지 확인 |
| 같은 thread_id로 다시 처리하면 409 | 실패한 스레드도 체크포인트가 남음 (5단계) | 새 thread_id 사용 |
| `sent_mail.jsonl`이 git에 올라감 | `logs/`가 ignore 안 됨 | `.gitignore`에 `logs/` 추가 |
