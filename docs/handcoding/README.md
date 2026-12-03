# 손코딩 가이드

[PLAN.md](../../PLAN.md)의 0~13단계를 보면서 직접 타이핑하는 가이드다. 설계 근거는 PLAN.md에 있다.

## 단계 문서의 구성

모든 단계 문서는 같은 순서로 되어 있다.

1. **이 단계의 문제**: 지금 코드로는 무엇이 안 되는지, 그래서 이 단계에서 무엇을 추가하는지.
2. **개념 노트**: 이 단계의 핵심 개념과 해당 교안 강의 링크. 교안과 공식 문서가 다른 부분은 여기에 적는다.
3. **코드**: 완성 코드. 타이핑 순서(의존받는 파일 먼저)대로 놓았고, 파일마다 "새 파일 / 추가 / 전체 교체"를 표시했다. 코드 위의 한두 줄은 왜 이렇게 짜는지에 대한 설명이다.
4. **확인하기**: 이 단계가 동작하는지 보는 명령과 기대 결과. 통과해야 다음 단계로 간다.

## 단계 목록

| 단계 | 문서 | 새로 다루는 것 |
| --- | --- | --- |
| 0 | [00-setup.md](./00-setup.md) | uv 프로젝트, PostgreSQL, `.env`, 공통 인프라 |
| 1 | [01-fixed-run.md](./01-fixed-run.md) | 값 객체, `TypedDict` 상태, Protocol 포트, 노드, 직선 그래프, 가짜 어댑터 |
| 2 | [02-refine-loop.md](./02-refine-loop.md) | 조건부 엣지, 보완 루프, `InMemorySaver`, `thread_id`, 상태 이력 |
| 3 | [03-real-model.md](./03-real-model.md) | 오디오 입력, `with_structured_output`, 프롬프트 구성 |
| 4 | [04-postgres.md](./04-postgres.md) | `AsyncPostgresSaver`, 커넥션 풀, 주소록 저장소 |
| 5 | [05-rest-api.md](./05-rest-api.md) | 업로드 검증, 오류 코드, 엔진·서비스·wiring, lifespan |
| 6 | [06-jinja2.md](./06-jinja2.md) | Jinja2 템플릿, 폼 업로드, 이력 화면 |
| 7 | [07-mcp.md](./07-mcp.md) | FastMCP 서버, 도구, MCP 클라이언트 |
| 8 | [08-langfuse.md](./08-langfuse.md) | 챌린지: 트레이스, 세션, 태그 |
| 9 | [09-rule-check.md](./09-rule-check.md) | 챌린지: 코드 규칙 + LLM 검수 |
| 10 | [10-approval.md](./10-approval.md) | 챌린지: `interrupt()`, `Command(resume=...)` |
| 11 | [11-same-name.md](./11-same-name.md) | 챌린지: 동명이인 되묻기 |
| 12 | [12-evals.md](./12-evals.md) | 챌린지: 평가셋, 정확도, 회귀 비교 |
| 13 | [13-streaming.md](./13-streaming.md) | 챌린지: `astream`, 진행 상황 표시 |

## 실행 환경

| 항목 | 값 |
| --- | --- |
| Python | 3.13 (uv) |
| 주요 패키지 | langgraph 1.2.25, langgraph-checkpoint-postgres 3.2.1, langchain 1.5.2, langchain-openai 1.8.5, fastapi 0.165.0, fastmcp 4.2.6, langfuse 5.3.0 |
| 모델 | 전사 `gpt-audio-1.5`, 추출·검수·보완 `gpt-6-luna` |
| 포트 | 앱 8000, MCP 8001, PostgreSQL 5435, Langfuse 3000 |

## 진행 체크리스트

- [ ] 0단계: 환경
- [ ] 1단계: 고정 데이터로 완주
- [ ] 2단계: 보완 루프와 이력
- [ ] 3단계: 실제 모델
- [ ] 4단계: PostgreSQL
- [ ] 5단계: REST API
- [ ] 6단계: Jinja2 화면
- [ ] 7단계: MCP
- [ ] 8~13단계: 챌린지

## 코드 검증 상태

각 단계 코드는 별도 환경에서 그 단계 시점의 코드만으로 실행해 확인한다. 확인한 결과를 단계마다 여기에 기록한다.

| 단계 | 확인한 것 | 날짜 |
| --- | --- | --- |
| 0 | PostgreSQL 17 컨테이너(5435) healthy, `check_db.py`로 체크포인트 테이블 4개 생성 | 2026-12-03 |
| 1 | 1단계 코드만으로 pytest 2개 통과 (Python 3.13.14) | 2026-12-03 |
| 2 | 2단계 코드만으로 pytest 누적 8개 통과, mermaid 출력 확인 | 2026-12-03 |
