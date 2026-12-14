# 음성 비즈니스 메일 에이전트

음성으로 남긴 업무 요청을 메일 초안으로 바꾸고, 수신자와 본문을 확인한 뒤 발송하는 웹 애플리케이션입니다. 녹음 파일을 업로드하면 전사 결과를 바탕으로 초안을 작성하고, 사용자는 브라우저에서 처리 진행 상황과 승인 대기 중인 초안을 확인할 수 있습니다.

## 메일 한 통이 발송되기까지

```mermaid
flowchart LR
    A[음성 업로드] --> B[전사 및 초안 생성]
    B --> C[주소록 조회]
    C -->|동명이인| D[사용자가 수신자 선택]
    C -->|일치하는 연락처 없음| X[연락처 확인 필요]
    C -->|수신자 확정| E[초안 검수]
    D --> E
    E -->|보완 필요| F[초안 보완]
    F --> E
    E -->|기준 충족 또는 보완 한도 도달| G[사용자 승인 대기]
    G -->|승인| H[MCP로 발송]
    G -->|거절| I[종료]
```

## 구현에서 중점을 둔 부분

- **수신자 확인** — 주소록에서 이름을 조회합니다. 후보가 여러 명이면 사용자의 선택을 기다리고, 후보가 없으면 연락처 확인이 필요한 상태로 종료합니다.
- **초안 품질 관리** — 모델의 검수 결과와 코드로 정의한 규칙을 함께 적용합니다. 보완은 최대 두 번으로 제한하고, 발송 직전에 사용자가 최종 결정을 내립니다.
- **실행 상태 저장 및 재개** — LangGraph와 PostgreSQL 체크포인트를 사용해 수신자 선택과 승인 단계에서 실행을 멈췄다가 같은 `thread_id`로 이어갑니다.
- **진행 상황과 품질 확인** — WebSocket으로 처리 이벤트를 보여주고, Langfuse를 설정하면 모델 호출을 추적할 수 있습니다. `evals/`에는 기준 데이터와 채점 코드가 있습니다.

## 기술 구성

| 영역 | 기술과 역할 |
| --- | --- |
| 웹 및 API | FastAPI, Jinja2, Tailwind CSS, WebSocket |
| 음성 및 텍스트 | Gemini로 음성 전사, OpenAI 모델로 초안 작성·검수·보완 |
| 워크플로 및 저장 | LangGraph로 분기와 재개, PostgreSQL에 주소록과 체크포인트 저장 |
| 발송 및 추적 | FastMCP 클라이언트로 발송 도구 호출, Langfuse로 선택적 추적 |

## 로컬 실행

Python 3.13 이상, `uv`, Docker Compose가 필요합니다. 아래 명령은 저장소 루트에서 실행합니다.

```powershell
Copy-Item .env.example .env
uv sync
docker compose up -d --wait postgres
```

`.env`에 `OPENAI_API_KEY`와 `GOOGLE_API_KEY`를 설정하고, 필요한 경우 사용할 수 있는 모델 이름으로 `LLM_MODEL`과 `AUDIO_MODEL`을 바꿉니다. Docker Compose의 PostgreSQL은 호스트의 `127.0.0.1:5436`에서 접속할 수 있습니다. Langfuse를 사용하지 않을 때는 `LANGFUSE_PUBLIC_KEY`와 `LANGFUSE_SECRET_KEY`를 비워 둡니다.

주소록에 넣은 이름을 음성 요청에 사용하면 수신자 조회와 승인 흐름을 확인할 수 있습니다. 실제 발송까지 확인하려면 `MCP_SERVER_URL`에 별도 MCP 서버를 연결해야 합니다. 서버는 `thread_id`, `to`, `subject`, `body`를 받는 `send_email` 도구를 제공하고, 응답에 `message_id`를 반환해야 합니다.

```powershell
uv run uvicorn main:app --app-dir src --reload
```

| 경로 | 기능 |
| --- | --- |
| `/` | 음성 파일 업로드 및 결과 확인 |
| `/live` | WebSocket으로 처리 단계 확인 |
| `/docs` | 음성 처리, 수신자 선택, 승인, 이력 조회 API 확인 |

## 테스트

```powershell
uv run pytest -q
```

테스트에는 초안 보완, PostgreSQL 연동, MCP 호출, 승인과 거절, 동명이인 선택, 실시간 이벤트 검증이 포함됩니다. PostgreSQL 연동 테스트는 기본적으로 별도 `voice_mail_test` 데이터베이스를 사용합니다.
