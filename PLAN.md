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
| 오디오 처리 | **모델 2개.** 오디오 모델 `gpt-audio-1.5`가 WAV를 전사하고, `gpt-6-luna`가 전사문에서 추출·검수·보완을 맡는다. | `gpt-6-luna`의 입력은 "text, image"뿐이다([모델 문서](https://developers.openai.com/api/docs/models/gpt-6-luna)). OpenAI 오디오 가이드는 오디오 입력에 "Chat Completions with an audio-capable model"을 쓰라고 하고 `gpt-audio-1.5`를 예로 든다([가이드](https://developers.openai.com/api/docs/guides/audio-chat-completions)). `gpt-audio-1.5`는 Responses API와 구조화 출력을 지원하지 않아 전사만 맡긴다([모델 문서](https://developers.openai.com/api/docs/models/gpt-audio-1.5)). |
| 오디오 형식 | **WAV만** 받는다. 업로드 한도 5 MiB. | 공식 가이드의 `input_audio` 예시는 모두 `"format": "wav"`이고 mp3는 문서에서 확인되지 않았다. |
| 오디오 전달 | 업로드 파일을 `data/uploads/<thread_id>.wav`로 저장하고 상태에는 **경로**만 둔다. | 명세 API가 "음성 파일 경로"를 받는다. 오디오 바이트를 상태에 넣으면 체크포인트마다 저장돼 커진다. 서버가 임의 경로를 읽지 않도록 경로는 서버가 만든다. |
| 새 수신자 처리 | 음성에 이메일이 있으면 등록·갱신, 없으면 **발송하지 않고 `NEEDS_CONTACT`로 종료**한다. | 명세의 "기본 이메일 규칙"은 실제 규칙이 없어 주소를 지어내게 된다. 동명이인은 챌린지 단계에서 사람에게 되묻는다. |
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
│   ├── shared/                  # 실습1 공통 인프라 (config, logger, APIResponse, 예외, DB 풀, LLM, MCP 클라이언트, Langfuse)
│   ├── voice_mail/
│   │   ├── domain/              # 값 객체·엔티티, 상태 스키마, Protocol 포트
│   │   ├── application/         # 유스케이스 서비스 (LangGraph·FastAPI 모름)
│   │   ├── infrastructure/      # langgraph/, openai/, postgres/, mcp/ 어댑터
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
    Engine --> Audio[gpt-audio-1.5 전사]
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
| 10 | 챌린지: 발송 전 사람 승인(`interrupt`) | 승인 대기 → API·화면에서 승인/수정/반려 후 재개 |
| 11 | 챌린지: 동명이인 되묻기 | 같은 이름 2명이면 멈추고 선택 후 재개 |
| 12 | 챌린지: 평가셋과 회귀 검증 | 평가셋 정확도 리포트, 프롬프트 변경 전후 비교 |
| 13 | 챌린지: 진행 상황 스트리밍 | 화면에 노드 진행이 실시간 표시 |

## API

| 요청 | 계약 |
| --- | --- |
| `POST /v1/voice-mail/process` | multipart `audio`(WAV, 5 MiB 이하), `thread_id`. 그래프를 끝까지 실행하고 요약을 `APIResponse`로 반환. |
| `GET /v1/voice-mail/{thread_id}/history` | 최신 상태와 체크포인트 목록(최신순). 없는 스레드는 404. |
| `POST /v1/voice-mail/{thread_id}/approval` | 챌린지 10. 승인/수정/반려로 재개. |

응답은 실습 공통 `APIResponse`(`success`, `code`, `message`, `errors`, `data`)를 쓴다. 오류 코드는 `SharedException`으로 던진다.

| 코드 | HTTP | 상황 |
| --- | --- | --- |
| `REQUEST_VALIDATION_ERROR` | 422 | 필드 누락·형식 오류 (실습 공통 처리기) |
| `INVALID_THREAD_ID` | 400 | `thread_id` 형식 오류 |
| `THREAD_NOT_FOUND` | 404 | 이력 없음 |
| `DUPLICATE_THREAD` | 409 | 이미 쓴 `thread_id` |
| `AUDIO_TOO_LARGE` | 413 | 5 MiB 초과 |
| `UNSUPPORTED_AUDIO` | 415 | WAV가 아님(파일 앞부분 `RIFF....WAVE` 검사) |
| `MODEL_UNAVAILABLE` | 502 | 모델 호출 실패 |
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

## 아직 확인하지 않은 것

- `gpt-audio-1.5`와 `gpt-6-luna`의 실제 호출(전사 품질, 구조화 출력 준수)은 API 키가 필요해 3단계에서 확인한다.
- 녹음 파일은 실제 이름 대신 가상의 이름과 주소를 쓴다.
