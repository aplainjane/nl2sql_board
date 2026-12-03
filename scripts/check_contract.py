"""Check that fixtures and generated types agree with contract/nl2sql.schema.json.

    python scripts/check_contract.py
"""

import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from nl2sql_showcase.contract import errors  # noqa: E402

ORDER = ["parse", "link", "plan", "sql"]


def main() -> int:
    problems = []
    for name, definition in (("1_parse.json", "ParsePayload"), ("2_link.json", "LinkPayload"),
                             ("3_plan.json", "PlanPayload"), ("4_sql.json", "SqlPayload"),
                             ("questions.json", "QuestionList")):
        problems += errors(json.loads((ROOT / "fixtures" / name).read_text(encoding="utf-8")), definition)

    events = [json.loads(l) for l in (ROOT / "fixtures" / "demo_run.jsonl").read_text(encoding="utf-8").splitlines() if l]
    for ev in events:
        problems += errors(ev, "RunEvent")
    # event order: run_started, then per stage started -> traces -> completed, then run_finished
    kinds = [(e["type"], e.get("stage")) for e in events]
    if kinds[0][0] != "run_started" or kinds[-1][0] != "run_finished":
        problems.append("demo_run.jsonl must start with run_started and end with run_finished")
    started = [s for t, s in kinds if t == "stage_started"]
    if started != ORDER:
        problems.append(f"stages started in order {started}, expected {ORDER}")
    if [e["seq"] for e in events] != list(range(1, len(events) + 1)):
        problems.append("seq must count 1, 2, 3 ...")
    sql = next(e["data"] for e in events if e["type"] == "stage_completed" and e["stage"] == "sql")
    if "".join(p["text"] for p in sql["parts"]) != sql["sql"]:
        problems.append("sql stage: parts do not join to sql")
    q = events[0]["task"]["question"]
    for m in next(e["data"] for e in events if e["type"] == "stage_completed" and e["stage"] == "parse")["mentions"]:
        if m["start"] is not None and q[m["start"]:m["end"]] != m["text"]:
            problems.append(f"mention {m['id']} position does not match its text")

    gen = subprocess.run([sys.executable, str(ROOT / "scripts" / "gen_types.py"), "--check"], capture_output=True, text=True)
    if gen.returncode:
        problems.append(gen.stderr.strip() or gen.stdout.strip())

    for p in problems:
        print("✗", p)
    print("契约检查通过" if not problems else f"{len(problems)} 处不符合契约")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
