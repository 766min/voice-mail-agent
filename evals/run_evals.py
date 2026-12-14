"""골든셋으로 추출 프롬프트 v1·v2를 실제 모델에 돌려 비교한다.

실행(루트에서, PowerShell): $env:PYTHONPATH = "src"; uv run python -m evals.run_evals
결과: evals/reports/report-<시각>.md, .csv
"""
import asyncio
import csv
from datetime import datetime
from pathlib import Path
from evals.prompts import EXTRACT_V1, EXTRACT_V2
from evals.scoring import FIELDS, Case, load_cases, score, summarize
from common.llm import get_llm
from voice_mail.infrastructure.llm.mail_writer import LlmMailWriter

HERE = Path(__file__).resolve().parent
VERSIONS = {"v1": EXTRACT_V1, "v2": EXTRACT_V2}
CONCURRENCY = 4   # 동시에 보내는 모델 요청 수. 한도 초과(429)가 나면 줄인다.
REPEATS = 3       # 같은 케이스를 몇 번 돌릴지. 모델 답이 매번 달라서 한 번만 돌리면 한두 건 차이가 우연일 수 있다.


async def run_case(writer: LlmMailWriter, version: str, case: Case, gate: asyncio.Semaphore, run: int = 1) -> dict:
    async with gate:
        try:
            facts, _ = await writer.extract(case.transcript)
        except Exception as exc:   # 한 건이 실패해도 나머지는 계속 채점한다
            return {"version": version, "id": case.id, "run": run, "category": case.category, "error": repr(exc),
                    **{f: False for f in FIELDS}}
    return {
        "version": version, "id": case.id, "run": run, "category": case.category, "error": "",
        "got_name": facts.recipient_name, "got_email": facts.recipient_email, "got_deadline": facts.deadline,
        **score(case, facts),
    }


def write_reports(rows: list[dict], summary: dict, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    columns = ["version", "id", "run", "category", *FIELDS, "got_name", "got_email", "got_deadline", "error"]
    with (out_dir / f"report-{stamp}.csv").open("w", encoding="utf-8-sig", newline="") as f:   # 엑셀 한글용 BOM
        writer = csv.DictWriter(f, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)

    keys = list(next(iter(summary.values())))
    lines = [f"# 추출 평가 {stamp} (케이스마다 {REPEATS}회 평균)", "", "| 지표 | " + " | ".join(summary) + " |", "| --- |" + " --- |" * len(summary)]
    lines += [f"| {k} | " + " | ".join(f"{summary[v][k]:.0%}" for v in summary) + " |" for k in keys]
    lines += ["", "## 틀린 항목", "", "| 버전 | id | 회차 | 틀린 필드 | 뽑은 값 (이름 / 이메일 / 기한) |", "| --- | --- | --- | --- | --- |"]
    for r in rows:
        wrong = [f for f in FIELDS if not r[f]]
        if wrong:
            got = r["error"] or f"{r.get('got_name')} / {r.get('got_email')} / {r.get('got_deadline')}"
            lines.append(f"| {r['version']} | {r['id']} | {r['run']} | {', '.join(wrong)} | {got} |")
    path = out_dir / f"report-{stamp}.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


async def main() -> None:
    cases = load_cases(HERE / "golden.csv")
    llm = get_llm()
    gate = asyncio.Semaphore(CONCURRENCY)
    jobs = [
        run_case(LlmMailWriter(llm, extract_system=prompt), version, case, gate, run)
        for version, prompt in VERSIONS.items()
        for case in cases
        for run in range(1, REPEATS + 1)
    ]
    rows = await asyncio.gather(*jobs)
    summary = summarize(rows)
    report = await asyncio.to_thread(write_reports, rows, summary, HERE / "reports")
    print(report.read_text(encoding="utf-8"))


if __name__ == "__main__":
    asyncio.run(main())
