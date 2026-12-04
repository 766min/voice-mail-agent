# 음성 비즈니스 메일 에이전트 구현 계획

**2026-12-03 · 1인 학습 프로젝트.** KANT 과정 Chapter 5 미니 프로젝트 #1(음성 비즈니스 메일 자동화 에이전트)을 Python으로 구현한다. 수업 실습([실습1] 스마트 여행 플래너)의 프로젝트 구조와 공통 인프라를 따르고, 코드는 [손코딩 가이드](./docs/handcoding/README.md)를 보며 직접 타이핑한다.

> **검증 원칙.** 교안 코드를 그대로 옮기지 않는다. 가이드의 모든 코드는 공식 문서와 실제 설치한 라이브러리 소스로 교차검증하고, 단계마다 실제로 실행해 확인한다. 교안과 공식 문서가 다르면 아래 [교안과 다르게 가는 부분](#교안과-다르게-가는-부분)에 근거를 남긴다.

## 목표

짧은 한국어 음성 메모(WAV)를 올리면 수신자·용건·마감 기한이 반영된 비즈니스 메일 초안이 만들어지고, 품질 검수와 보완을 거쳐 모의 발송된다. 예: "김민수 님께 12월 7일 오후 3시까지 회의 안건을 보내 달라고 요청해 줘."

| 과제 명세의 구현 목표 | 이 프로젝트에서 |
| --- | --- |
| 멀티모달 챗 모델(`init_chat_model`)의 네이티브 오디오 입력 | `init_chat_model`로 만든 오디오 모델에 WAV를 직접 넣어 전사한다. |
| 엔티티 추출로 상태 누적, 주소록 자동 갱신 | 전사문에서 구조화 출력으로 수신자·기한을 뽑고, PostgreSQL 주소록과 동기화한다. |
| 조건부 엣지로 품질 평가와 재생성 루프 | 1~5점 검수, 3점 이하면 보완 후 재검수(최대 2회). |
| `AsyncPostgresSaver` 상태 저장, FastAPI REST API | 실행 이력을 체크포인트로 남기고 처리·이력 API를 제공한다. |
| Jinja2 화면 | 업로드 폼, 결과, 이력 페이지. |
| (추가 필수) MCP | 메일 발송을 FastMCP 서버의 도구로 분리하고, 외부 MCP 클라이언트용 음성 메일 도구도 제공한다. |

## 결정 사항

| 항목 | 결정 | 근거 |
| --- | --- | --- |
| 2회 보완 후에도 3점 이하 | **명세 분기식대로 발송**하고 `quality_passed=false`를 기록한다. | 명세 Step 3: "quality_score >= 4 이거나 iteration_count >= 2인 경우: send_email". 사용자 결정(2026-12-03). |
| 오디오 처리 | **모델 2개.** `gemini-3.5-flash`가 WAV를 전사하고, `gpt-6-luna`가 전사문에서 추출·검수·보완을 맡는다. | `gpt-6-luna`의 입력은 "text, image"뿐이다([모델 문서](https://developers.openai.com/api/docs/models/gpt-6-luna)). 과정 키로 직접 호출해도 "Audio input is not available"이 났고, 과정 키에는 OpenAI 오디오 모델 권한이 없다. 과정 공지에 따라 전사는 Gemini 3.5 Flash(Google AI Studio 키, 하루 무료 쿼터)로 한다([오디오 문서](https://ai.google.dev/gemini-api/docs/audio)). |
| 오디오 형식 | **WAV만** 받는다. 업로드 한도 5 MiB. | Gemini는 `audio/wav`를 지원하고 요청 하나는 20 MB까지다([오디오 문서](https://ai.google.dev/gemini-api/docs/audio)). 파일 앞부분 검사(`RIFF....WAVE`)가 간단하고, 5 MiB면 20 MB 한도 안쪽이다. |
| 오디오 전달 | 업로드 파일을 `data/uploads/<thread_id>.wav`로 저장하고 상태에는 **경로**만 둔다. | 명세 API가 "음성 파일 경로"를 받는다. 오디오 바이트를 상태에 넣으면 체크포인트마다 저장돼 커진다. 서버가 임의 경로를 읽지 않도록 경로는 서버가 만든다. |
| 새 수신자 처리 | 음성에 이메일이 있으면 등록·갱신, 없으면 **발송하지 않고 `NEEDS_CONTACT`로 종료**한다. | 명세의 "기본 이메일 규칙"은 실제 규칙이 없어 주소를 지어내게 된다. 동명이인은 챌린지 단계에서 사람에게 되묻는다. |
| 사람 승인 (10단계) | **승인 링크 방식.** 그래프가 발송 직전에 `interrupt()`로 멈추고 `status=PENDING_APPROVAL`과 승인 링크(`/voice-mail/{thread_id}/approve?token=...`)를 돌려준다. 승인자가 링크를 열면 초안을 보는 화면이 뜨고, 승인·수정·반려 버튼을 누르면 같은 `thread_id`로 `Command(resume=...)`를 보내 재개한다. | 튜터 권장(2026-12-04). 승인이 몇 시간 뒤에 와도 PostgreSQL 체크포인터(4단계)에 멈춘 상태가 남아 있어 재개할 수 있다([Interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts), [Checkpointers](https://docs.langchain.com/oss/python/langgraph/checkpointers)). 세부 규칙은 아래 "승인 링크 규칙". |
| 발송 | 실제 메일은 보내지 않는다. MCP 서버의 `send_email` 도구가 로그 파일에 기록하고 `simulated_sent`를 반환한다. | 명세 Step 2-5: "콘솔에 로깅하고 발송 완료 상태 메시지를 기록". |
| 포트 | 앱 `8000`, MCP `8001`, 앱 PostgreSQL `5435`, Langfuse `3000`(이미 실행 중) | 이 PC에서 5432(ax-rag-db), 5433(Langfuse), 5434(planner-db)가 이미 사용 중이다. |

## 교안과 다르게 가는 부분

설치 버전 기준: langgraph 1.2.25, langgraph-checkpoint-postgres 3.2.1, langchain 1.5.2, langchain-openai 1.8.5, fastmcp 4.2.6, langfuse 5.3.0 (교안 실습과 같은 버전).

| 교안 | 이 프로젝트 | 근거 |
| --- | --- | --- |
| 3장 3강은 `compile(interrupt_before=[...])`로 승인 대기를 만든다. | 실습1처럼 노드 안에서 `interrupt()`를 부르고 `Command(resume=...)`로 재개한다. | LangGraph 공식 문서: "Static interrupts are **not** recommended for human-in-the-loop workflows." ([Interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts)) |
| 실습 공통 MCP 서버는 `transport="sse"`. | `transport="http"`(Streamable HTTP, 경로 `/mcp`). | FastMCP 공식 문서: "We recommend using HTTP transport instead of SSE for all new projects." ([Running Your Server](https://gofastmcp.com/deployment/running-server)) SSE로 바꾸는 것은 한 줄 차이라 문서에 같이 적는다. |
| 실습1 `config.py`는 `LANGFUSE_HOST`를 읽는다. | `LANGFUSE_BASE_URL`을 쓴다. | 설치된 langfuse 소스(`environment_variables.py`): "Deprecated. Use LANGFUSE_BASE_URL instead." |
| 실습1은 Langfuse 이벤트 전송 종료 처리가 없다. | 앱 종료(lifespan)와 스크립트 끝에서 `get_client().shutdown()`을 부른다. | Langfuse 문서: 종료 전에 shutdown해야 모든 이벤트가 flush된다. ([LangChain 연동](https://langfuse.com/integrations/frameworks/langchain)) |
| 2장 3강 자가 수정 루프는 반복 횟수 없이 `recursion_limit`으로만 막는다. | 상태에 `iteration_count`를 두고 라우터가 2회에서 멈춘다. | 명세 Step 3이 2회 한도를 요구한다. `recursion_limit`은 오류로 끝나는 안전장치일 뿐 분기가 아니다. |
| 챕터4 프롬프트 강의는 `ChatOpenAI(model="gpt-5-mini", temperature=0)`. | `init_chat_model(..., reasoning_effort="low")`, temperature 없음. | `gpt-6-luna`는 추론 모델이며 `reasoning.effort`로 제어한다([모델 문서](https://developers.openai.com/api/docs/models/gpt-6-luna)). `init_chat_model`이 `reasoning_effort`를 `ChatOpenAI`에 그대로 넘기는 것을 설치 버전으로 확인했다. |

| 교안 `.env`는 `localhost` | `127.0.0.1` | 이 PC에서 `localhost`가 IPv6 `::1`로 먼저 풀리고 Docker 포트가 응답하지 않아 연결이 멈췄다(직접 확인). |
| 윈도우 이벤트 루프 언급 없음 | 스크립트·테스트·서버에서 Selector 이벤트 루프 사용 | 윈도우 기본 루프로는 psycopg가 "Psycopg cannot use the 'ProactorEventLoop' to run in async mode" 오류를 낸다(직접 확인). |
| 교안 `MemorySaver` | `InMemorySaver` | 설치 소스에 `MemorySaver`는 하위 호환용 별칭으로 남아 있다. |

확인했지만 교안 그대로 가는 것: `AsyncConnectionPool(kwargs={"autocommit": True})` + `AsyncPostgresSaver(conn)`. 설치 소스에서 체크포인터가 커서마다 `row_factory=dict_row`를 직접 지정하므로 풀에 `row_factory`를 주지 않아도 동작한다. 마이그레이션에 트랜잭션 밖에서만 되는 인덱스 생성이 있어 `autocommit=True`는 필요하다. 실제 PostgreSQL로 4단계에서 다시 확인한다.

## 구조

수업 실습의 구조를 따른다. 앱은 루트 uv 프로젝트이고, MCP 서버는 별도 uv 프로젝트(`mcp-server/`)다.

```text
voice-mail-agent/
├── pyproject.toml / .env.example / compose.yaml
├── src/
│   ├── common/                  # 공통 인프라 (실습1 shared를 한 폴더로: pydantic-settings 설정, logger, APIResponse, 예외, DB 풀, LLM, Langfuse)
│   ├── voice_mail/
│   │   ├── domain/              # 값 객체·엔티티, 상태 스키마, Protocol 포트
│   │   ├── application/         # 유스케이스 서비스 (LangGraph·FastAPI 모름)
│   │   ├── infrastructure/      # langgraph/, llm/, memory/, postgres/, mcp/ 어댑터
│   │   └── presentation/        # FastAPI 라우터, DTO, Jinja2 템플릿
│   ├── wiring/                  # 어댑터 생성과 dependency_overrides
│   └── main.py                  # FastAPI 앱과 lifespan
├── tests/                       # pytest (가짜 어댑터로 그래프·API 검증)
├── mcp-server/                  # FastMCP 서버 (send_email 도구 + 음성 메일 도구)
├── evals/                       # 챌린지: 평가셋과 회귀 검증
└── docs/handcoding/             # 단계별 손코딩 가이드
```

```mermaid
flowchart LR
    Web[Jinja2 화면] -->|HTTP| API[FastAPI :8000]
    Client[외부 MCP 클라이언트] -->|MCP http| MCP[FastMCP :8001]
    MCP -->|process / history| API
    API --> App[VoiceMailApplicationService]
    App --> Engine[LangGraph 엔진]
    Engine --> DB[(PostgreSQL :5435<br/>체크포인트 + contacts)]
    Engine --> Audio[gemini-3.5-flash 전사]
    Engine --> Luna[gpt-6-luna 추출·검수·보완]
    Engine -->|send_email 도구| MCP
```

의존 방향은 `presentation → application → domain`이고, `infrastructure`는 `domain/service/`의 Protocol을 구현한다. 그래프 노드는 LLM·주소록·발송기를 직접 만들지 않고 주입받는다. 그래서 1~2단계는 API 키 없이 가짜 어댑터로 전체 흐름을 검증할 수 있다.

## 그래프

```mermaid
flowchart TD
    S([START]) --> A[process_audio<br/>전사 + 엔티티 추출 + 초안]
    A --> C[sync_contacts]
    C -->|이메일 확정| Q[critique_draft]
    C -->|이메일 없음| N[NEEDS_CONTACT 종료]
    Q -->|4점 이상| M[send_email]
    Q -->|3점 이하, 보완 2회 미만| R[refine_draft]
    R --> Q
    Q -->|보완 2회 도달| M
    M --> E([END])
    N --> E
```

| 노드 | 하는 일 |
| --- | --- |
| `process_audio` | 오디오 모델로 전사하고, Luna 구조화 출력으로 수신자 이름·이메일, 용건, 기한 문구, 제목·본문을 만든다. 없는 사실은 `None`. |
| `sync_contacts` | 이름으로 주소록을 찾는다. 음성에 이메일이 있으면 등록(`CREATED`) 또는 갱신(`UPDATED`), 없고 주소록에 있으면 `MATCHED`, 둘 다 없으면 `UNRESOLVED`. |
| `critique_draft` | 공손함·명확성·기한 포함을 기준으로 1~5점과 피드백. |
| `refine_draft` | 피드백과 원래 사실로 제목·본문을 다시 쓰고 `iteration_count += 1`. 수신자와 기한은 바꾸지 않는다. |
| `send_email` | MCP `send_email` 도구 호출, `quality_passed`와 발송 결과 기록. |

모델 호출 실패는 노드에서 잡지 않고 그래프 밖으로 올린다. 엔진이 받아 `MODEL_UNAVAILABLE`(502)로 바꾼다. 교안 2장 7강은 오류를 상태 필드에 담아 fallback 노드로 보내는 방식인데, 모델 장애는 메일 처리 결과가 아니라 인프라 장애이기 때문이다. 실패 직전까지의 체크포인트는 남아 있어서 이력으로 어디서 멈췄는지 볼 수 있다.

## 단계

| 단계 | 내용 | 완료 기준 |
| --- | --- | --- |
| 0 | 환경: uv 프로젝트, 의존성, PostgreSQL, `.env`, 공통 인프라 | `docker compose ps` healthy, `scripts/check_db.py`가 체크포인트 테이블 4개 출력 |
| 1 | 도메인·상태·포트, 가짜 어댑터, 직선 그래프 | pytest: 점수 4 → 보완 0회, 발송 1건 |
| 2 | 조건부 엣지, 보완 루프, `InMemorySaver`, 이력 | pytest: `2→4`, `2→3→4`, `2→3→3` 세 경로와 thread별 이력 |
| 3 | 실제 모델: 오디오 전사, 구조화 출력, 프롬프트 | 실제 WAV 1건의 전사·추출 결과를 사람이 대조 |
| 4 | `AsyncPostgresSaver`, PostgreSQL 주소록 | 재시작 후 같은 `thread_id` 이력, 저장된 연락처 재사용 |
| 5 | FastAPI: 업로드 검증, 처리·이력 API, 오류 코드, wiring | curl로 200·404·409·413·415 확인 |
| 6 | Jinja2 화면 | 브라우저에서 업로드 → 결과 → 새로고침 후 이력 |
| 7 | MCP: `send_email` 도구, 외부 클라이언트용 음성 메일 도구 | 그래프가 MCP로 발송, MCP 클라이언트로 처리·이력 호출 |
| 8 | 챌린지: Langfuse 추적 | 한 요청의 노드별 트레이스가 같은 세션에 묶임 |
| 9 | 챌린지: 검수 이중화(코드 규칙 + LLM) | 기한 누락 초안은 LLM 점수와 관계없이 3점 이하 |
| 10 | 챌린지: 승인 링크로 발송 전 사람 승인(`interrupt`) | 처리 결과에 승인 링크가 나옴 → 링크 화면에서 승인/수정/반려 → 같은 `thread_id`로 재개. 서버를 재시작한 뒤 눌러도 재개됨 |
| 11 | 챌린지: 동명이인 되묻기 | 같은 이름 2명이면 멈추고 선택 후 재개 |
| 12 | 챌린지: 평가셋과 회귀 검증 | 평가셋 정확도 리포트, 프롬프트 변경 전후 비교 |
| 13 | 챌린지: 진행 상황 스트리밍 | 화면에 노드 진행이 실시간 표시 |

## API

| 요청 | 계약 |
| --- | --- |
| `POST /v1/voice-mail/process` | multipart `audio`(WAV, 5 MiB 이하), `thread_id`. 그래프를 끝까지 실행하고 요약을 `APIResponse`로 반환. |
| `GET /v1/voice-mail/{thread_id}/history` | 최신 상태와 체크포인트 목록(최신순). 없는 스레드는 404. |
| `GET /voice-mail/{thread_id}/approve?token=...` | 챌린지 10. 승인 링크가 여는 Jinja2 화면. 초안과 수신자를 보여 주기만 하고 상태는 바꾸지 않는다. |
| `POST /v1/voice-mail/{thread_id}/approval` | 챌린지 10. `token`과 `decision`(approve/edit/reject), 수정 시 제목·본문. 토큰을 확인한 뒤 `Command(resume=...)`로 재개. |
| `POST /v1/voice-mail/{thread_id}/contact-choice` | 챌린지 11. `email`(후보 중 하나). 동명이인으로 멈춘 스레드를 재개. 토큰 없음(뒤의 승인이 발송을 막는다). |
| `GET /`, `POST /voice-mail`, `GET /voice-mail/{thread_id}` | 6단계 Jinja2 화면: 업로드 폼, 처리 후 303으로 결과 화면, 결과·이력 화면. |
| `WS /ws/voice-mail/{thread_id}`, `GET /live` | 챌린지 13. WAV 바이트 한 개를 받아 노드가 끝날 때마다 진행 메시지를 보낸다. |

응답은 실습 공통 `APIResponse`(`success`, `code`, `message`, `errors`, `data`)를 쓴다. 오류 코드는 `SharedException`으로 던진다.

### 승인 링크 규칙 (챌린지 10)

| 규칙 | 이유 |
| --- | --- |
| 승인은 `send_email` 앞에 **별도 노드**(`await_approval`)로 두고, 그 노드에서는 `interrupt()`만 부른다. 발송은 승인 뒤 노드에서 한다. | 재개되면 멈춘 노드가 처음부터 다시 실행된다. `interrupt()` 앞에 발송이 있으면 두 번 보낸다. 공식 문서: "The node restarts from the beginning of the node where the interrupt was called when resumed." ([Interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts)) |
| 링크에 `thread_id`만 넣지 않고, 멈출 때 서버가 만든 **무작위 토큰**(`secrets.token_urlsafe`)을 함께 넣는다. 승인 요청의 토큰은 `secrets.compare_digest`로 비교한다. | `thread_id`는 클라이언트가 정하는 값이라 추측될 수 있다. 링크만 알면 누구나 승인하는 구조를 막는다. |
| 링크(GET)는 화면만 보여 주고, 승인은 화면의 버튼(POST)으로만 한다. | 메일 앱이나 메신저의 링크 미리보기가 GET을 먼저 열어 보는 경우가 있다. GET으로 승인되면 사람이 누르지 않아도 발송된다. |
| 재개할 때 스레드가 아직 `PENDING_APPROVAL`인지 먼저 확인한다. 아니면 409를 돌려준다. | 같은 링크를 두 번 누르거나, 이미 반려된 스레드를 승인하는 경우를 막는다. 공식 문서도 외부 승인일 때 재개 시점에 상태를 다시 확인하라고 권한다. |
| 승인자에게 링크를 전하는 방법은 처리 결과 화면과 API 응답의 `approval_url`이다. | 실제 메신저나 메일 연동은 범위 밖이다. MCP 발송 도구로 승인자에게 보내는 것은 선택 과제로 남긴다. |

| 코드 | HTTP | 상황 |
| --- | --- | --- |
| `REQUEST_VALIDATION_ERROR` | 422 | 필드 누락·형식 오류 (실습 공통 처리기) |
| `INVALID_THREAD_ID` | 400 | `thread_id` 형식 오류 |
| `THREAD_NOT_FOUND` | 404 | 이력 없음 |
| `DUPLICATE_THREAD` | 409 | 이미 쓴 `thread_id` |
| `AUDIO_TOO_LARGE` | 413 | 5 MiB 초과 |
| `UNSUPPORTED_AUDIO` | 415 | WAV가 아님(파일 앞부분 `RIFF....WAVE` 검사) |
| `INVALID_APPROVAL_TOKEN` | 403 | 승인 링크의 토큰이 틀림 (챌린지 10) |
| `NOT_PENDING_APPROVAL` | 409 | 승인 대기 중이 아닌 스레드에 승인 요청 (이미 처리됨 등) |
| `NOT_PENDING_CHOICE` | 409 | 수신자 선택 대기 중이 아닌 스레드 (챌린지 11) |
| `INVALID_CONTACT_CHOICE` | 400 | 후보에 없는 이메일을 고름 (챌린지 11) |
| `INVALID_MAIL_CONTENT` | 422 | 빈 제목·본문, 형식이 틀린 이메일 등 도메인 규칙 위반 |
| `MODEL_UNAVAILABLE` | 502 | 모델 호출 실패 |
| `MAIL_SEND_FAILED` | 502 | MCP 발송 도구 호출 실패 (서버 꺼짐 등) |
| `INTERNAL_SERVER_ERROR` | 500 | 그 외 |

## 교안 참조

가이드의 개념 노트가 연결하는 강의다.

| 주제 | 강의 |
| --- | --- |
| 상태 스키마, 노드·엣지 | Ch5 [1장 3강](https://app.notion.com/p/a44d7350d19282018e6301182a4688ed), [1장 4강](https://app.notion.com/p/b71d7350d1928318b97c01878b27da41), [2장 1강](https://app.notion.com/p/89bd7350d19282c4aa1d813da688ef55) |
| 조건부 엣지, 순환 | Ch5 [1장 5강](https://app.notion.com/p/62bd7350d1928398a1c981aaea1e8907), [1장 6강](https://app.notion.com/p/8e4d7350d19283319f4d0176a456d6a6), [2장 2강](https://app.notion.com/p/eb9d7350d19282569797819b3369368d) |
| 자가 수정 루프 | Ch5 [2장 3강](https://app.notion.com/p/ed3d7350d1928267b844816fa0c25cc2), Ch4 [4장 3강 Critique-Revise](https://app.notion.com/p/4f3d7350d192825ebc5e012266613e0e) |
| 예외 처리 | Ch5 [2장 7강](https://app.notion.com/p/48ad7350d19282428ad38113a842d58c), Ch4 [6장 1강](https://app.notion.com/p/496d7350d192836eb7408156eb86f6d8) |
| 체크포인터, 외부 DB | Ch5 [3장 1강](https://app.notion.com/p/0f9d7350d19283b3b96f01a7287ec6a7), [3장 2강](https://app.notion.com/p/a46d7350d192839a8f1601c522de4004) |
| 사람 승인, 상태 수정, 이력 | Ch5 [3장 3강](https://app.notion.com/p/893d7350d19282f09914818f1ca3a288), [3장 4강](https://app.notion.com/p/1e9d7350d192832483d001d96ec03a39), [3장 5강](https://app.notion.com/p/6add7350d192820c91a381f4810775b3) |
| 스트리밍 | Ch5 [3장 6강](https://app.notion.com/p/e27d7350d192831c9a9481f2e661dd18) |
| Langfuse, API 서빙 | Ch5 [5장 1강](https://app.notion.com/p/4aad7350d192827aaf5b81cae4676282), [5장 3강](https://app.notion.com/p/1e6d7350d19282d28c8981461d8f0fdf) |
| 구조화 출력, 프롬프트 구성 | Ch4 [5장 3강](https://app.notion.com/p/099d7350d19283cf874581f5be297fd0), [2장 2강](https://app.notion.com/p/07ad7350d192832eaedc81bd32f09083), [2장 3강 구분자](https://app.notion.com/p/e2bd7350d1928365af9b01c8966c6151) |
| 평가셋, 회귀 검증 | Ch4 [9장 1강](https://app.notion.com/p/56bd7350d19282a794d70126918e4204), RAG [7장 7강](https://app.notion.com/p/14ad7350d1928314800601498424a781) |
| 프로젝트 구조, 공통 인프라, MCP | Ch5 [실습1](https://app.notion.com/p/aa1d7350d1928352826e018a6c4a0a53), [실습 공통 FastMCP](https://app.notion.com/p/656d7350d1928284937e81488a171459) |

## 구현하면서 바뀐 것 (2026-12-04)

검증 환경에서 실제로 돌려 보다가 찾은 것들이다. 단계 문서에 이유와 함께 반영했다.

| 단계 | 바뀐 것 | 계기 |
| --- | --- | --- |
| 4 | 테스트는 앱 DB가 아니라 테스트 전용 DB `voice_mail_test`를 쓴다. `DatabaseManager(settings)`에 `model_copy(update={"database_url": ...})`로 테스트 DB 주소를 넘긴다. | 주소록 테스트의 `DROP TABLE contacts`가 앱 주소록을 지웠다. |
| 7 | 모델 호출에 `timeout=60`, `max_retries=2`(0단계 `common/llm.py`가 설정에서 받는다). 모델 오류 메시지는 `{exc!r}`로 예외 종류를 남긴다. | Gemini 503 뒤 재시도 요청이 6분 넘게 응답 없이 멈췄다(기본값 timeout 없음, 재시도 6회). |
| 7 | MCP `process_voice_mail` 도구는 `.wav` 경로만 연다. | 도구 인자로 MCP 서버 PC의 아무 파일이나 읽을 수 있었다. |
| 8 | Langfuse 키가 빈 문자열이면 추적을 끈다. 엔진은 콜백 목록을 만드는 함수(`get_langfuse_callback`, 꺼지면 `[]`)를 받는다. 종료 때도 꺼져 있으면 `get_client()`를 부르지 않는다. | SDK는 키가 `None`일 때만 스스로 꺼진다. 키 없이 `get_client()`를 부르면 인증 경고가 난다. |
| 0 | 공통 인프라를 `src/common/` 한 폴더에 두고 pydantic-settings로 바꿨다. `setup_logging()`은 시작 때 한 번 부르고, 500 오류는 미들웨어에서 잡는다. `.env`의 `postgresql+psycopg://`는 `database.py`에서 `postgresql://`로 바꾼다. | 설정 오류를 시작 시점에 잡으려고. psycopg는 `+psycopg` 주소를 받지 않는다(`ProgrammingError`). |
| 12 | 추출 결과의 `"null"`·빈 문자열을 `None`으로 바꾼다. 앱 프롬프트는 v1 유지. | 평가에서 v2 프롬프트가 이름 자리에 문자열 `"null"`을 넣었다. 3회 평균 v1 100%, v2 92%. |
| 13 | WebSocket에서 만든 승인 링크의 `ws://`를 `http://`로 바꾼다. 진행 메시지는 노드 결과 전체가 아니라 `ProgressEvent`만 보낸다. | 교안처럼 `send_json(update)`를 하면 승인 토큰이 진행 메시지로 나간다. |

## 아직 확인하지 않은 것

- 3단계에서 실제 호출로 확인했다(2026-12-04). TTS 음성의 이메일 `minsu`가 `minsoo`로 전사되어 틀린 주소로 발송되는 사례가 나왔다. 말로 불러 준 이메일은 믿을 수 없으므로 9단계(규칙 검사)와 10단계(발송 전 승인)에서 다룬다.
- 녹음 파일은 실제 이름 대신 가상의 이름과 주소를 쓴다.
- **8단계 Langfuse 화면:** `.env`에 Langfuse 키가 없어 실제 트레이스·세션 화면은 아직 못 봤다. 테스트(가짜 추적기)로 세션 id·태그 전달만 확인했다.
- **실제 Gemini로 7·13단계 끝까지:** 2026-12-04 오후에 Gemini가 503/504(과부하)를 내다가 무료 한도(하루 20회)까지 소진돼 429가 났다. MCP 경유 처리와 WebSocket 진행 표시는 전사기만 고정 문장으로 바꿔서 확인했다. 한도가 풀리면 `memo1.wav`로 한 번 더 돌려 본다.
- **Gemini 모델 이름:** 429 응답의 한도 정보에 `gemini-3.6-flash`가 찍혔다. `gemini-3.5-flash` 요청이 다른 모델 한도로 집계되는 것인지는 확인하지 않았다.
