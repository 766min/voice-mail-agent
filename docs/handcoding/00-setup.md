# 0단계. 환경과 공통 인프라

> **완료 기준:** `docker compose ps`에서 PostgreSQL이 `healthy`이고, `uv run python scripts/check_db.py`가 체크포인트 테이블 4개를 출력한다.

## 이 단계의 문제

빈 폴더에서는 아무것도 실행할 수 없다. 이 프로젝트는 수업 [실습1] 스마트 여행 플래너와 같은 뼈대 위에 올라간다. 그 뼈대는 설정, 로거, 표준 응답, 예외 처리기, DB 풀, LLM 팩토리다. 이번 단계에서는 그 뼈대와 PostgreSQL을 먼저 준비하고, 앱이 DB에 붙어 체크포인트 테이블을 만들 수 있는지까지 확인한다.

## 개념 노트

### 공통 인프라(`src/common/`)가 하는 일

실습1의 `shared/core`, `shared/infra`와 역할은 같다. 파일이 8개뿐이라 한 폴더(`common/`)에 둔다. 도메인(`voice_mail`)은 이 모듈들을 가져다 쓰기만 한다.

| 파일 | 역할 |
| --- | --- |
| `config.py` | `.env`를 읽어 설정을 한곳에 모은다. pydantic-settings로 타입을 검사해서, 키가 없거나 값이 틀리면 **앱이 시작할 때** 바로 실패한다. |
| `logger.py` | 모든 모듈이 같은 형식으로 로그를 찍게 한다. 로그마다 요청 ID가 붙는다. |
| `schemas.py` | 모든 API 응답을 `APIResponse(success, code, message, errors, data)` 한 모양으로 통일한다. |
| `exceptions.py`, `exception_handlers.py` | 비즈니스 예외를 던지면 FastAPI가 알맞은 HTTP 상태와 `APIResponse.fail`로 바꿔 준다. 예상 못 한 오류는 500으로 한 번만 로그를 남긴다. |
| `database.py` | PostgreSQL 커넥션 풀을 열고, LangGraph 체크포인트 테이블을 만든다. |
| `llm.py` | 모델 객체를 만드는 함수. 노드는 이 함수로만 모델을 얻는다. 시간 제한과 재시도 횟수를 설정에서 받는다. |
| `observability.py` | Langfuse를 켜고 끄고, 콜백 핸들러를 만든다(8단계에서 사용). |

### 교안보다 한 걸음 더 간 부분 (pydantic-settings 등)

| 교안(실습1) | 여기서는 | 왜 |
| --- | --- | --- |
| `os.getenv`로 읽는 `Settings` 클래스, 모듈에 `settings` 객체 | `BaseSettings` + `get_settings()`(`lru_cache`) | 타입 검사와 필수 키 검사를 시작 시점에 한다. `extra="ignore"`가 없으면 `.env`에 클래스에 없는 키가 하나만 있어도 오류가 난다([pydantic-settings 문서](https://docs.pydantic.dev/latest/concepts/pydantic_settings/)). 필드 이름은 대소문자를 가리지 않아서 `openai_api_key`가 `.env`의 `OPENAI_API_KEY`를 읽는다. |
| 키는 `str` | `SecretStr` | 설정 객체를 출력하거나 로그에 찍어도 키가 `**********`로 가려진다. |
| `logging.basicConfig`를 import할 때 실행 | `setup_logging()`을 앱·스크립트 시작에서 한 번 부른다, 요청 ID 필터 | import 순서에 따라 설정이 덮이는 일이 없다. 요청 ID는 `ContextVar`라서 동시에 들어온 요청끼리 섞이지 않는다. |
| `exception_handler(Exception)` | HTTP 미들웨어에서 잡는다 | `Exception` 처리기는 `ServerErrorMiddleware`가 응답 뒤 예외를 다시 던져서 uvicorn이 traceback을 한 번 더 찍는다(설치 소스 `starlette/middleware/errors.py`). |
| 예외 코드는 문자열, 생성자 인자 | `ErrorCode`(StrEnum), 클래스 속성 | 오타가 import 오류로 드러나고, 하위 클래스는 속성만 바꾸면 된다. |
| 모듈에 `db_manager` 객체 | `DatabaseManager(settings)`를 쓰는 쪽에서 만든다, `check=check_connection` | 테스트가 다른 주소를 넘기기 쉽다(4단계). DB가 재시작돼 끊긴 연결을 빌려주기 전에 걸러 낸다([psycopg-pool 문서](https://www.psycopg.org/psycopg3/docs/advanced/pool.html)). |
| 모델 객체를 매번 새로 만든다, 시간 제한 없음 | `lru_cache`로 한 번만, `timeout`·`max_retries` | 모델 호출이 무한정 멈추지 않는다(7단계에서 실제로 겪은 문제). |
| Langfuse 키를 환경변수에서 SDK가 읽는다 | `Langfuse(public_key=..., ...)`에 직접 넘긴다 | pydantic-settings는 `.env` 값을 `os.environ`에 올리지 않는다. 그래서 SDK가 환경변수에서 키를 찾지 못한다. |

### 교안과 다르게 쓴 부분

설치 버전(langgraph 1.2.25, langgraph-checkpoint-postgres 3.2.1, fastapi 0.165.0, psycopg-pool 3.3.3, langfuse 5.3.0)의 소스와 공식 문서로 확인했다.

| 교안(실습1) | 여기서는 | 근거 |
| --- | --- | --- |
| `.env`에 `localhost` | `127.0.0.1` | 이 PC에서는 `localhost`가 IPv6 `::1`로 먼저 풀리고, Docker 포트가 그 주소에서 응답하지 않아 연결이 멈췄다. `127.0.0.1`로는 바로 연결됐다(직접 실행해 확인). |
| `AsyncConnectionPool(...)` 생성자에서 풀을 연다 | `open=False`로 만들고 `await pool.open()` | psycopg-pool 소스의 경고 문구: "opening the async pool ... in the constructor is deprecated". |
| `status.HTTP_422_UNPROCESSABLE_ENTITY` | `status.HTTP_422_UNPROCESSABLE_CONTENT` | starlette 소스의 경고 문구: "'HTTP_422_UNPROCESSABLE_ENTITY' is deprecated". |
| `config.py`가 `LANGFUSE_HOST`를 읽는다 | `LANGFUSE_BASE_URL` | langfuse 소스(`environment_variables.py`): "Deprecated. Use LANGFUSE_BASE_URL instead." |
| 모델 하나(`gpt-6-luna`) | 전사 모델 `gemini-3.5-flash`를 추가 (과정 공지) | `gpt-6-luna`의 입력은 "text, image"뿐이다([모델 문서](https://developers.openai.com/api/docs/models/gpt-6-luna)). 과정 키로 오디오를 넣으면 "Audio input is not available"이 나고, 과정 키는 오디오 모델 권한도 없다(직접 호출해 확인). 그래서 공지대로 전사는 Gemini 3.5 Flash가 맡는다([오디오 문서](https://ai.google.dev/gemini-api/docs/audio)). |
| `.env`의 `postgresql+psycopg://` 주소를 그대로 씀 | `database.py`에서 `postgresql://`로 바꿔 넘긴다 | psycopg는 SQLAlchemy식 `+psycopg` 주소를 받지 않는다. 그대로 넘기면 `ProgrammingError: missing "=" after "postgresql+psycopg://..."`가 난다(직접 실행해 확인). |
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
uv add fastapi uvicorn pydantic pydantic-settings python-dotenv httpx jinja2 python-multipart langchain langchain-core langchain-openai langchain-google-genai langgraph langgraph-checkpoint-postgres "psycopg[binary,pool]" langfuse fastmcp mcp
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
# 텍스트 모델: 추출·검수·보완
OPENAI_API_KEY="sk-..."
LLM_PROVIDER="openai"
LLM_MODEL="gpt-6-luna"
REASONING_EFFORT="low"

# 오디오 모델: 음성 전사 (키는 Google AI Studio에서 발급)
GOOGLE_API_KEY="..."
AUDIO_PROVIDER="google_genai"
AUDIO_MODEL="gemini-3.5-flash"

# PostgreSQL (체크포인트 + 주소록). localhost 대신 127.0.0.1
DATABASE_URL="postgresql+psycopg://postgres:postgres@127.0.0.1:5435/voice_mail"

# 업로드 파일 저장 폴더
UPLOAD_DIR="data/uploads"

# FastMCP 서버 (7단계)
MCP_SERVER_URL="http://127.0.0.1:8001/mcp"

# Langfuse (8단계). 비워 두면 추적을 끈다. 8단계에서 채운다.
LANGFUSE_PUBLIC_KEY=""
LANGFUSE_SECRET_KEY=""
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

### 6. `src/common/config.py` — 새 파일

필수 키(`OPENAI_API_KEY`, `GOOGLE_API_KEY`)는 기본값이 없다. `.env`에 없으면 `get_settings()`를 처음 부를 때 `ValidationError`가 난다. 오디오 키는 필드 이름과 `.env` 이름이 달라서 `validation_alias`로 잇는다.

```py
from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    # extra="ignore": 기본값 forbid면 .env에 정의 안 된 키가 하나만 있어도 시작 시 오류
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # 텍스트 모델 : 추출/검수/보완
    openai_api_key: SecretStr # 기본값 없음 -> 없으면 앱 시작 시 바로 실패
    llm_provider: str = "openai"
    llm_model: str = "gpt-6-luna"
    reasoning_effort: Literal["low", "medium", "high"] = "low"

    # 오디오 모델 : 음성 전사 (.env 이름은 GOOGLE_API_KEY)
    audio_api_key: SecretStr = Field(validation_alias="GOOGLE_API_KEY")
    audio_provider: str = "google_genai"
    audio_model: str = "gemini-3.5-flash"

    # LLM 호출 공통
    llm_timeout_seconds: float = 60.0
    llm_max_retries: int = 2

    # PostgreSQL (psycopg는 postgresql://형식만 받는다)
    database_url: str = "postgresql://postgres:postgres@127.0.0.1:5435/voice_mail"
    db_pool_min_size: int = 1
    db_pool_max_size: int = 10
    db_pool_timeout_seconds: float = 10.0

    upload_dir: str = "data/uploads"
    mcp_server_url: str = "http://127.0.0.1:8001/mcp"

    # Langfuse (키를 비워 두면 추적을 끈다)
    langfuse_public_key: str = ""
    langfuse_secret_key: SecretStr = SecretStr("")
    langfuse_base_url: str = "http://127.0.0.1:3000"

    logging_mode: Literal["debug", "info", "warning", "error"] = "info"
    logger_name: str = "voice-mail-api"


@lru_cache
def get_settings() -> Settings:
    return Settings()
```

### 7. `src/common/logger.py` — 새 파일

`setup_logging()`은 앱이나 스크립트 시작에서 한 번만 부른다. 부르기 전에는 `INFO` 로그가 보이지 않는다. 요청 ID는 5단계 미들웨어가 넣고, 그 밖에서는 `-`로 찍힌다.

```py
import logging
import logging.config
from contextvars import ContextVar

# 요청마다 다른 값을 갖는 변수. 미들웨어가 요청 시작 때 값을 넣는다.
request_id_var: ContextVar[str] = ContextVar("request_id", default="-")


class RequestIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_var.get()
        return True

def setup_logging(level: str = "info") -> None:
    """앱 시작(lifespan)이나 스크립트 시작에서 한 번만 호출한다."""
    logging.config.dictConfig({
        "version": 1,
        "disable_existing_loggers": False,
        "filters": {"request_id": {"()": RequestIdFilter}},
        "formatters": {
            "default": {
                "format": "%(asctime)s [%(levelname)s] [%(request_id)s] %(name)s (%(filename)s:%(lineno)d) - %(message)s",
                "datefmt": "%Y-%m-%d %H:%M:%S",
            }
        },
        "handlers": {
            "console": {"class": "logging.StreamHandler", "formatter": "default", "filters": ["request_id"]}
        },
        "root": {"level": level.upper(), "handlers": ["console"]},
    })

def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
```

### 8. `src/common/schemas.py` — 새 파일

`errors`는 `Any` 없이 실제로 쓰는 모양만 적는다.

```py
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
    
```

### 9. `src/common/exceptions.py` — 새 파일

새 예외는 클래스 속성 세 개만 바꿔서 만든다. 이 프로젝트의 도메인 오류(5단계)는 FastAPI를 모르게 하려고 이 클래스를 쓰지 않는다.

```py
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
```

### 10. `src/common/exception_handlers.py` — 새 파일

처리기는 세 단계다. 우리가 던진 `AppException`은 그 상태 코드로, 요청 형식 오류는 422로, 나머지 예상 못 한 오류는 미들웨어에서 500으로 바꾼다. 응답 헤더 `X-Request-ID`로 로그와 요청을 짝지을 수 있다.

```py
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
    
```

### 11. `src/common/database.py` — 새 파일

앱 시작 때 풀을 열고 체크포인트 테이블을 만든다. 풀을 열기 전에 `pool`을 쓰면 원인이 보이는 `RuntimeError`를 낸다.

```py
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg import AsyncConnection
from psycopg_pool import AsyncConnectionPool

from common.config import Settings
from common.logger import get_logger

logger = get_logger(__name__)


class DatabaseManager:
    """PostgreSQL 연결 풀과 LangGraph 체크포인터를 관리한다."""

    def __init__(self, settings: Settings):
        self._settings = settings
        self._pool: AsyncConnectionPool | None = None

    @property
    def pool(self) -> AsyncConnectionPool:
        if self._pool is None:
            raise RuntimeError("DB 풀이 열리지 않았습니다. initialize()를 먼저 호출하세요.")
        return self._pool

    async def initialize(self) -> None:
        s = self._settings
        # autocommit=True : 체크포인터 마이그레이션의 CREATE INDEX CONCURRENTLY는 트랜잭션 안에서 실행할 수 없다.
        # check : 연결을 빌려주기 전에 살아 있는지 확인한다 (DB 재시작 뒤 끊긴 연결 방지)
        # psycopg는 postgresql:// 형식만 받는다. SQLAlchemy식 postgresql+psycopg:// 주소를 바꿔 준다.
        self._pool = AsyncConnectionPool(
            conninfo=s.database_url.replace("postgresql+psycopg://", "postgresql://"),
            min_size=s.db_pool_min_size,
            max_size=s.db_pool_max_size,
            timeout=s.db_pool_timeout_seconds,
            kwargs={"autocommit": True},
            check=AsyncConnectionPool.check_connection,
            open=False,
        )
        await self._pool.open(wait=True)
        async with self._pool.connection() as conn:
            await AsyncPostgresSaver(conn).setup()
        logger.info("[DB] 풀 열기와 체크포인트 테이블 준비 완료")

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.close()
            self._pool = None
            logger.info("[DB] 풀 종료 완료")

    @staticmethod
    def get_checkpointer(conn: AsyncConnection) -> AsyncPostgresSaver:
        return AsyncPostgresSaver(conn)
```

### 12. `src/common/llm.py` — 새 파일

`model_provider`를 빼면 `gemini`로 시작하는 모델은 `google_vertexai`로 추론되니 반드시 적는다.

```py
from functools import lru_cache

from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel

from common.config import get_settings


@lru_cache
def get_llm() -> BaseChatModel:
    """추출/검수/보완용 텍스트 모델. 한 번 만들어 재사용한다."""
    s = get_settings()
    return init_chat_model(
        model=s.llm_model,
        model_provider=s.llm_provider,
        api_key=s.openai_api_key,
        reasoning_effort=s.reasoning_effort,
        timeout=s.llm_timeout_seconds,
        max_retries=s.llm_max_retries,
    )

@lru_cache
def get_audio_llm() -> BaseChatModel:
    """음성 전사용 모델. model_provider를 빼면 gemini 이름이 google_vertexai로 추론된다."""
    s = get_settings()
    return init_chat_model(
        model=s.audio_model,
        model_provider=s.audio_provider,
        api_key=s.audio_api_key,
        timeout=s.llm_timeout_seconds,
        max_retries=s.llm_max_retries,
    )
```

### 13. `src/common/observability.py` — 새 파일

키가 둘 다 있을 때만 켠다. SDK는 키가 `None`일 때만 스스로 꺼지고, 빈 문자열이면 켜진 채로 전송하다 인증 오류가 난다(설치 소스 `langfuse/_client/client.py`). 켜졌는지는 모듈 변수 `_enabled`에 기억해 두고, `get_langfuse_callback()`은 꺼져 있으면 빈 목록을 돌려준다. 그래서 쓰는 쪽(8단계 엔진)은 켜졌는지 따로 묻지 않는다. 종료할 때도 꺼져 있으면 `get_client()`를 부르지 않는다. 부르면 빈 클라이언트를 새로 만들면서 인증 경고를 찍는다(직접 실행해 확인).

```py
from langfuse import Langfuse, get_client
from langfuse.langchain import CallbackHandler

from common.config import Settings
from common.logger import get_logger

logger = get_logger(__name__)

_enabled = False # init_langfuse가 클라이언트를 만들었을 때만 True


def init_langfuse(settings: Settings) -> bool:
    """앱 시작 때 한 번 호출한다. 키가 하나라도 없으면 추적을 끄고 False를 돌려준다."""
    global _enabled
    secret_key = settings.langfuse_secret_key.get_secret_value()
    if not (settings.langfuse_public_key and secret_key):
        logger.info("[Langfuse] 키가 없어 추적을 끕니다.")
        _enabled = False
        return False
    # Langfuse 클라이언트는 싱글턴이라, 여기서 한 번 만들면 CallbackHandler()가 이것을 쓴다.
    Langfuse(
        public_key=settings.langfuse_public_key,
        secret_key=secret_key,
        base_url=settings.langfuse_base_url,
    )
    _enabled = True
    return True

def get_langfuse_callback() -> list[CallbackHandler]:
    """그래프 실행 config의 callback에 그대로 넣는다. 추적이 꺼져 있으면 빈 리스트."""
    return [CallbackHandler()] if _enabled else []


def shutdown_langfuse() -> None:
    """앱 종료 때 호출한다. 아직 보내지 않은 추적 데이터를 내보낸다."""
    if _enabled:
        get_client().shutdown()
```

### 14. `scripts/check_db.py` — 새 파일

DB 연결과 체크포인트 테이블 생성을 확인하는 스크립트다. `scripts/`는 `src/`와 나란히 **프로젝트 루트**에 둔다. 그래서 실행할 때 `PYTHONPATH`에 `src`를 넣어 `common`을 import할 수 있게 한다.

```py
import asyncio
import sys
from common.config import get_settings
from common.database import DatabaseManager
from common.logger import setup_logging

db_manager = DatabaseManager(get_settings())

async def main() -> None:
    await db_manager.initialize()
    async with db_manager.pool.connection() as conn:
        cur = await conn.execute("SELECT tablename FROM pg_tables WHERE tablename LIKE 'checkpoint%' ORDER BY 1")
        print([row[0] for row in await cur.fetchall()])
    await db_manager.close()

if __name__ == "__main__":
    setup_logging(get_settings().logging_mode)
    # 윈도우의 기본 이벤트 루프(Proactor)로는 psycopg 비동기 연결을 열 수 없다.
    # 그래서 윈도우에서만 Selector 루프를 쓰게 지정한다. 맥·리눅스는 기본값(None) 그대로 된다.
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
- **`ModuleNotFoundError: No module named 'common'`.** `$env:PYTHONPATH = "src"`를 빠뜨렸다.
- **`ValidationError: ... openai_api_key Field required`.** `.env`에 키가 없거나, `.env`가 없는 폴더에서 실행했다. `env_file=".env"`는 현재 폴더 기준이라 프로젝트 루트에서 실행한다.
- **`ProgrammingError: missing "=" after "postgresql+psycopg://..."`.** `database.py`에서 주소의 `+psycopg`를 떼는 줄이 빠졌다.
- **로그가 하나도 안 보인다.** `setup_logging()`을 부르지 않았다.
- **포트 충돌.** `docker ps`로 5435를 쓰는 컨테이너가 있는지 본다. 바꾸려면 `compose.yaml`과 `.env`의 포트를 같이 바꾼다.
