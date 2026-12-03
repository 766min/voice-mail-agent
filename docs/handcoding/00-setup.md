# 0단계. 환경과 공통 인프라

> **완료 기준:** `docker compose ps`에서 PostgreSQL이 `healthy`이고, `uv run python scripts/check_db.py`가 체크포인트 테이블 4개를 출력한다.

## 이 단계의 문제

빈 폴더에서는 아무것도 실행할 수 없다. 이 프로젝트는 수업 [실습1] 스마트 여행 플래너와 같은 뼈대 위에 올라간다. 그 뼈대는 설정, 로거, 표준 응답, 예외 처리기, DB 풀, LLM 팩토리다. 이번 단계에서는 그 뼈대와 PostgreSQL을 먼저 준비하고, 앱이 DB에 붙어 체크포인트 테이블을 만들 수 있는지까지 확인한다.

## 개념 노트

### 공통 인프라(`src/shared/`)가 하는 일

실습1에서 만든 것과 같다. 도메인(`voice_mail`)은 이 모듈들을 가져다 쓰기만 한다.

| 파일 | 역할 |
| --- | --- |
| `core/config.py` | `.env`를 읽어 설정을 한곳에 모은다. |
| `core/logger.py` | 모든 모듈이 같은 형식으로 로그를 찍게 한다. |
| `core/schemas.py` | 모든 API 응답을 `APIResponse(success, code, message, errors, data)` 한 모양으로 통일한다. |
| `core/exceptions.py`, `core/exception_handlers.py` | 비즈니스 예외를 던지면 FastAPI가 알맞은 HTTP 상태와 `APIResponse.fail`로 바꿔 준다. |
| `infra/database.py` | PostgreSQL 커넥션 풀을 열고, LangGraph 체크포인트 테이블을 만든다. |
| `infra/llm.py` | 모델 객체를 만드는 함수. 노드는 이 함수로만 모델을 얻는다. |
| `infra/observability.py` | Langfuse 콜백 핸들러를 만든다(8단계에서 사용). |

### 교안과 다르게 쓴 부분

설치 버전(langgraph 1.2.25, langgraph-checkpoint-postgres 3.2.1, fastapi 0.165.0, psycopg-pool 3.3.3, langfuse 5.3.0)의 소스와 공식 문서로 확인했다.

| 교안(실습1) | 여기서는 | 근거 |
| --- | --- | --- |
| `.env`에 `localhost` | `127.0.0.1` | 이 PC에서는 `localhost`가 IPv6 `::1`로 먼저 풀리고, Docker 포트가 그 주소에서 응답하지 않아 연결이 멈췄다. `127.0.0.1`로는 바로 연결됐다(직접 실행해 확인). |
| `AsyncConnectionPool(...)` 생성자에서 풀을 연다 | `open=False`로 만들고 `await pool.open()` | psycopg-pool 소스의 경고 문구: "opening the async pool ... in the constructor is deprecated". |
| `status.HTTP_422_UNPROCESSABLE_ENTITY` | `status.HTTP_422_UNPROCESSABLE_CONTENT` | starlette 소스의 경고 문구: "'HTTP_422_UNPROCESSABLE_ENTITY' is deprecated". |
| `config.py`가 `LANGFUSE_HOST`를 읽는다 | `LANGFUSE_BASE_URL` | langfuse 소스(`environment_variables.py`): "Deprecated. Use LANGFUSE_BASE_URL instead." |
| 모델 하나(`gpt-6-luna`) | 오디오 모델 `gpt-audio-1.5`를 추가 | `gpt-6-luna`의 입력은 "text, image"뿐이다([모델 문서](https://developers.openai.com/api/docs/models/gpt-6-luna)). 오디오는 Chat Completions에서 오디오 모델로 넣는다([오디오 가이드](https://developers.openai.com/api/docs/guides/audio-chat-completions)). |
| 윈도우 이벤트 루프 언급 없음 | 스크립트에서 `loop_factory=asyncio.SelectorEventLoop` | 윈도우 기본 루프로 psycopg 비동기 연결을 열면 "Psycopg cannot use the 'ProactorEventLoop' to run in async mode" 오류가 난다(직접 실행해 확인). |

교안 그대로 가는 것: 풀 옵션은 `autocommit=True`만 준다. 체크포인터는 커서를 열 때마다 `row_factory=dict_row`를 직접 지정하므로 풀에 따로 줄 필요가 없다(설치 소스 `langgraph/checkpoint/postgres/aio.py`). 반면 `autocommit=True`는 꼭 필요하다. 마이그레이션에 `CREATE INDEX CONCURRENTLY`가 있는데(`base.py`), 이 문장은 트랜잭션 안에서 실행할 수 없다.

### 포트

| 서비스 | 포트 | 비고 |
| --- | --- | --- |
| 앱 PostgreSQL | 5435 | 이 PC는 5432(ax-rag-db), 5433(Langfuse), 5434(planner-db)를 이미 쓰고 있다. |
| FastAPI 앱 | 8000 | 5단계부터 |
| FastMCP 서버 | 8001 | 7단계부터 |
| Langfuse | 3000 | 이미 실행 중인 것을 그대로 쓴다(8단계). |

## 코드

### 1. 프로젝트 만들기

프로젝트 루트(`voice-mail-agent/`)에서 실행한다. 옵션 없이 `uv init`을 하면 지금 uv 버전(0.12)에서는 `src/voice_mail_agent/` 패키지 구조와 `build-system`이 생겨 실습 구조와 달라진다. `--app --no-package`로 단순 구조를 만들고, git은 GitHub 레포를 연결할 때 직접 하도록 `--vcs none`을 준다. `uv init`이 만드는 `main.py`는 쓰지 않으니 지운다.

```powershell
uv init --app --no-package --vcs none --python 3.13 --name voice-mail-agent
```

```powershell
Remove-Item main.py
```

```powershell
uv add fastapi uvicorn pydantic python-dotenv httpx jinja2 python-multipart langchain langchain-core langchain-openai langgraph langgraph-checkpoint-postgres "psycopg[binary,pool]" langfuse fastmcp mcp
```

```powershell
uv add --dev pytest pytest-asyncio
```

### 2. `pyproject.toml` — 끝에 추가

`package = false`는 uv가 이 프로젝트를 라이브러리로 설치하려다 빌드 오류가 나는 것을 막는다(실습1과 같다). pytest 설정은 `src/`를 import 경로에 넣고 `async def` 테스트를 바로 돌리게 한다.

```toml
[tool.uv]
package = false

[tool.pytest.ini_options]
pythonpath = ["src"]
testpaths = ["tests"]
asyncio_mode = "auto"
asyncio_default_fixture_loop_scope = "function"
```

### 3. `compose.yaml` — 새 파일

앱 전용 PostgreSQL이다. 이름 있는 볼륨에 데이터를 두어 컨테이너를 지워도 주소록과 이력이 남는다.

```yaml
services:
  postgres:
    image: postgres:17
    environment:
      POSTGRES_USER: postgres
      POSTGRES_PASSWORD: postgres
      POSTGRES_DB: voice_mail
    ports:
      - "127.0.0.1:5435:5432"
    volumes:
      - voice_mail_pg:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U postgres -d voice_mail"]
      interval: 5s
      timeout: 3s
      retries: 10

volumes:
  voice_mail_pg:
```

### 4. `.env.example` — 새 파일

레포에 올리는 견본이다. 이 파일을 복사해 `.env`를 만들고 실제 키를 넣는다. `.env`는 `.gitignore`에 이미 들어 있다.

```txt
# OpenAI (텍스트: 추출·검수·보완 / 오디오: 전사)
OPENAI_API_KEY="sk-..."
LLM_PROVIDER="openai"
LLM_MODEL="gpt-6-luna"
REASONING_EFFORT="low"
AUDIO_MODEL="gpt-audio-1.5"

# PostgreSQL (체크포인트 + 주소록). localhost 대신 127.0.0.1
DATABASE_URL="postgresql+psycopg://postgres:postgres@127.0.0.1:5435/voice_mail"

# 업로드 파일 저장 폴더
UPLOAD_DIR="data/uploads"

# FastMCP 서버 (7단계)
MCP_SERVER_URL="http://127.0.0.1:8001/mcp"

# Langfuse (8단계)
LANGFUSE_PUBLIC_KEY="pk-lf-..."
LANGFUSE_SECRET_KEY="sk-lf-..."
LANGFUSE_BASE_URL="http://127.0.0.1:3000"

# 로거
LOGGING_MODE="info"
LOGGER_NAME="voice-mail-api"
```

```powershell
Copy-Item .env.example .env
```

### 5. `.gitignore` — 추가

이미 있는 내용 아래에 업로드 폴더를 추가한다.

```txt
# 업로드한 음성 파일
data/
```

### 6. `src/shared/core/config.py` — 새 파일

```py
import os
from dotenv import load_dotenv

load_dotenv()

class Settings:
    # 텍스트 모델: 추출·검수·보완 (gpt-6-luna 추론 모델)
    API_KEY: str = os.getenv("OPENAI_API_KEY", "")
    LLM_PROVIDER: str = os.getenv("LLM_PROVIDER", "openai")
    LLM_MODEL: str = os.getenv("LLM_MODEL", "gpt-6-luna")
    REASONING_EFFORT: str = os.getenv("REASONING_EFFORT", "low")

    # 오디오 모델: 음성 전사 (gpt-6-luna는 오디오 입력을 받지 않는다)
    AUDIO_MODEL: str = os.getenv("AUDIO_MODEL", "gpt-audio-1.5")

    # PostgreSQL 접속 정보 (체크포인트 + 주소록)
    DATABASE_URL: str = os.getenv(
        "DATABASE_URL",
        "postgresql+psycopg://postgres:postgres@127.0.0.1:5435/voice_mail",
    )

    # 업로드한 음성 파일을 저장할 폴더
    UPLOAD_DIR: str = os.getenv("UPLOAD_DIR", "data/uploads")

    # FastMCP 서버 엔드포인트 (Streamable HTTP)
    MCP_SERVER_URL: str = os.getenv("MCP_SERVER_URL", "http://127.0.0.1:8001/mcp")

    # Langfuse 설정 (LANGFUSE_HOST는 deprecated, LANGFUSE_BASE_URL을 쓴다)
    LANGFUSE_PUBLIC_KEY: str = os.getenv("LANGFUSE_PUBLIC_KEY", "")
    LANGFUSE_SECRET_KEY: str = os.getenv("LANGFUSE_SECRET_KEY", "")
    LANGFUSE_BASE_URL: str = os.getenv("LANGFUSE_BASE_URL", "http://127.0.0.1:3000")

settings = Settings()
```

### 7. `src/shared/core/logger.py` — 새 파일

`force=True`는 다른 라이브러리가 먼저 로깅을 설정했더라도 이 설정으로 덮어쓴다.

```py
import logging
import os
from dotenv import load_dotenv

load_dotenv()

log_mode = os.getenv("LOGGING_MODE", "info").lower()
log_level = logging.DEBUG if log_mode == "debug" else logging.INFO

LOG_FORMAT = "%(asctime)s [%(levelname)s] %(name)s (%(filename)s:%(lineno)d) - %(message)s"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"

logging.basicConfig(
    level=log_level,
    format=LOG_FORMAT,
    datefmt=DATE_FORMAT,
    force=True,
)

def get_logger(name: str | None = None) -> logging.Logger:
    logger_name = name or os.getenv("LOGGER_NAME", "voice-mail-api")
    return logging.getLogger(logger_name)

logger = get_logger()
```

### 8. `src/shared/core/schemas.py` — 새 파일

```py
from datetime import datetime, timezone
from typing import Any, Generic, TypeVar
from pydantic import BaseModel, Field

T = TypeVar("T")

class APIResponse(BaseModel, Generic[T]):
    success: bool = Field(description="처리 성공 여부")
    code: str | None = Field(None, description="비즈니스 식별 코드 (성공 시 OK, 실패 시 에러 코드)")
    message: str | None = Field(None, description="설명 메시지")
    errors: dict[str, list[str]] | list[str] | Any | None = Field(None, description="세부 오류 내용")
    data: T | None = Field(None, description="응답 데이터")
    responded_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="응답 시각(UTC)",
    )

    @classmethod
    def ok(
        cls,
        data: T | None = None,
        message: str = "요청이 성공적으로 처리되었습니다.",
        code: str = "OK",
    ) -> "APIResponse[T]":
        return cls(success=True, code=code, message=message, errors=None, data=data)

    @classmethod
    def fail(
        cls,
        message: str,
        code: str = "BAD_REQUEST",
        errors: dict[str, list[str]] | list[str] | Any | None = None,
    ) -> "APIResponse[None]":
        return cls(success=False, code=code, message=message, errors=errors, data=None)
```

### 9. `src/shared/core/exceptions.py` — 새 파일

```py
from typing import Generic, TypeVar
from fastapi import status

T = TypeVar("T")

class SharedException(Exception, Generic[T]):
    """애플리케이션 전역 비즈니스 예외 기본 클래스"""
    def __init__(
        self,
        message: str,
        status_code: int = status.HTTP_400_BAD_REQUEST,
        error_code: str = "BAD_REQUEST",
        errors: T | None = None,
    ):
        self.message = message
        self.status_code = status_code
        self.error_code = error_code
        self.errors: T | None = errors
        super().__init__(message)

class BadRequestException(SharedException[T]):
    def __init__(self, message: str, error_code: str = "BAD_REQUEST", errors: T | None = None):
        super().__init__(message=message, status_code=status.HTTP_400_BAD_REQUEST, error_code=error_code, errors=errors)

class NotFoundException(SharedException[None]):
    def __init__(self, message: str = "리소스를 찾을 수 없습니다.", error_code: str = "NOT_FOUND"):
        super().__init__(message=message, status_code=status.HTTP_404_NOT_FOUND, error_code=error_code, errors=None)
```

### 10. `src/shared/core/exception_handlers.py` — 새 파일

처리기는 세 단계다. 우리가 던진 `SharedException`은 그 상태 코드로, 요청 형식 오류는 422로, 나머지 예상 못 한 오류는 500으로 바꾼다.

```py
from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from shared.core.exceptions import SharedException
from shared.core.logger import get_logger
from shared.core.schemas import APIResponse

logger = get_logger(__name__)

def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(SharedException)
    async def shared_exception_handler(request: Request, exc: SharedException):
        logger.warning("비즈니스 예외 [%s]: %s (path: %s)", exc.error_code, exc.message, request.url.path)
        return JSONResponse(
            status_code=exc.status_code,
            content=APIResponse.fail(code=exc.error_code, message=exc.message, errors=exc.errors).model_dump(mode="json"),
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError):
        errors_map: dict[str, list[str]] = {}
        for err in exc.errors():
            loc = ".".join(str(item) for item in err["loc"] if item != "body")
            errors_map.setdefault(loc or "non_field_errors", []).append(err["msg"])
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content=APIResponse.fail(code="REQUEST_VALIDATION_ERROR", message="요청 입력값 검증 실패", errors=errors_map).model_dump(mode="json"),
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception):
        logger.exception("시스템 오류 발생: %s", exc)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=APIResponse.fail(code="INTERNAL_SERVER_ERROR", message="서버 내부 오류가 발생했습니다.").model_dump(mode="json"),
        )
```

### 11. `src/shared/infra/database.py` — 새 파일

풀은 앱이 시작할 때 한 번 열고 끝날 때 닫는다. 체크포인터는 요청마다 풀에서 연결을 빌려 만든다(4단계에서 사용).

```py
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg_pool import AsyncConnectionPool
from shared.core.config import settings
from shared.core.logger import get_logger

logger = get_logger(__file__)

class DatabaseManager:
    """애플리케이션 전역 PostgreSQL 연결 풀 및 LangGraph 체크포인터 팩토리"""
    def __init__(self):
        # postgresql+psycopg:// DSN을 기본 postgresql:// 형식으로 정규화
        self.db_url = settings.DATABASE_URL.replace("postgresql+psycopg://", "postgresql://")
        self.pool: AsyncConnectionPool | None = None

    async def initialize(self) -> None:
        logger.info("[DB] 전역 PostgreSQL 풀 초기화 시작")
        # autocommit=True: 체크포인터 마이그레이션의 CREATE INDEX CONCURRENTLY는 트랜잭션 안에서 실행할 수 없다.
        self.pool = AsyncConnectionPool(
            conninfo=self.db_url,
            max_size=20,
            kwargs={"autocommit": True},
            open=False,
        )
        await self.pool.open()

        # 체크포인트 저장용 전역 테이블 셋업 (checkpoints, checkpoint_blobs, checkpoint_writes)
        async with self.pool.connection() as conn:
            saver = AsyncPostgresSaver(conn)
            await saver.setup()
        logger.info("[DB] PostgresSaver 테이블 마이그레이션 완료")

    async def close(self) -> None:
        if self.pool:
            await self.pool.close()
            logger.info("[DB] 전역 PostgreSQL 풀 종료 완료")

    def get_checkpointer(self, conn) -> AsyncPostgresSaver:
        return AsyncPostgresSaver(conn)

db_manager = DatabaseManager()
```

### 12. `src/shared/infra/llm.py` — 새 파일

모델 두 개를 만든다. `reasoning_effort`는 `init_chat_model`이 `ChatOpenAI`에 그대로 넘긴다(설치 버전으로 확인). 오디오 모델은 Chat Completions에서만 오디오를 받으므로 `use_responses_api=False`로 고정한다.

```py
from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel
from shared.core.config import settings

def get_llm() -> BaseChatModel:
    """추출·검수·보완용 텍스트 모델 (추론 모델이라 temperature 대신 reasoning_effort)"""
    return init_chat_model(
        model=settings.LLM_MODEL,
        model_provider=settings.LLM_PROVIDER,
        api_key=settings.API_KEY,
        reasoning_effort=settings.REASONING_EFFORT,
    )

def get_audio_llm() -> BaseChatModel:
    """음성 전사용 오디오 모델 (오디오 입력은 Chat Completions API에서만 받는다)"""
    return init_chat_model(
        model=settings.AUDIO_MODEL,
        model_provider=settings.LLM_PROVIDER,
        api_key=settings.API_KEY,
        use_responses_api=False,
    )
```

### 13. `src/shared/infra/observability.py` — 새 파일

```py
from langfuse.langchain import CallbackHandler

class ObservabilityManager:
    @staticmethod
    def get_langfuse_handler() -> CallbackHandler:
        """
        최신 Langfuse SDK 기준 콜백 핸들러 반환.
        LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY, LANGFUSE_BASE_URL는
        .env(os.environ)에서 라이브러리가 자동 로드합니다.
        """
        return CallbackHandler()
```

### 14. `scripts/check_db.py` — 새 파일

DB 연결과 체크포인트 테이블 생성을 확인하는 스크립트다.

```py
import asyncio
import sys
from shared.infra.database import db_manager

async def main() -> None:
    await db_manager.initialize()
    async with db_manager.pool.connection() as conn:
        cur = await conn.execute("SELECT tablename FROM pg_tables WHERE tablename LIKE 'checkpoint%' ORDER BY 1")
        print([row[0] for row in await cur.fetchall()])
    await db_manager.close()

if __name__ == "__main__":
    # 윈도우 기본 이벤트 루프(Proactor)는 psycopg 비동기 연결을 지원하지 않는다.
    loop_factory = asyncio.SelectorEventLoop if sys.platform == "win32" else None
    asyncio.run(main(), loop_factory=loop_factory)
```

## 확인하기

PostgreSQL을 띄운다. `healthy`가 될 때까지 기다린다.

```powershell
docker compose up -d --wait postgres
```

```powershell
docker compose ps
```

기대 결과: `postgres` 서비스가 `Up ... (healthy)`이고 포트가 `127.0.0.1:5435->5432/tcp`.

체크포인트 테이블을 만든다. `src/`를 import 경로에 넣어 실행한다.

```powershell
$env:PYTHONPATH = "src"; uv run python scripts/check_db.py
```

기대 결과(로그 아래 마지막 줄):

```text
['checkpoint_blobs', 'checkpoint_migrations', 'checkpoint_writes', 'checkpoints']
```

## 자주 막히는 곳

- **`check_db.py`가 아무 출력 없이 멈춘다.** `DATABASE_URL`에 `localhost`가 들어 있는지 본다. `127.0.0.1`로 바꾼다. 풀은 연결에 실패해도 오류를 바로 내지 않고 계속 재시도하기 때문에 멈춘 것처럼 보인다.
- **`Psycopg cannot use the 'ProactorEventLoop'` 오류.** 스크립트 마지막 줄의 `loop_factory`를 빠뜨렸다.
- **`ModuleNotFoundError: No module named 'shared'`.** `$env:PYTHONPATH = "src"`를 빠뜨렸다.
- **포트 충돌.** `docker ps`로 5435를 쓰는 컨테이너가 있는지 본다. 바꾸려면 `compose.yaml`과 `.env`의 포트를 같이 바꾼다.
