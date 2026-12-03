"""Write the example data in fixtures/ and check it against the contract.

The example is BIRD mini-dev item minidev-195 (database: financial). The values, row counts and results
below were read from the real database on the server (read-only); the stage outputs are hand-written in
the shape the model is asked to produce, so the frontend can be shown without running a model.

    python scripts/build_fixtures.py
"""

import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from nl2sql_showcase.contract import check  # noqa: E402

OUT = ROOT / "fixtures"
QUESTION = "In which district did the female client born on 1976-01-29 open her account?"
RUN_ID = "demo-minidev-195"

TASK = {"source": "bird", "question_id": "minidev-195", "db_id": "financial", "question": QUESTION,
        "evidence": "", "difficulty": "simple"}


def mention(mid, text, kind, label):
    start = QUESTION.index(text)
    return {"id": mid, "text": text, "start": start, "end": start + len(text), "kind": kind, "label": label}


PARSE = {
    "summary": "要找一位特定女客户（按出生日期确定）开户所在的地区，答案是一个地区名。",
    "question": QUESTION,
    "mentions": [
        mention("m1", "district", "attribute", "要返回的：地区（名称）"),
        mention("m2", "female", "value", "性别 = 女"),
        mention("m3", "client", "entity", "客户"),
        mention("m4", "born on 1976-01-29", "time", "出生日期 = 1976-01-29"),
        mention("m5", "open her account", "entity", "她开的账户"),
    ],
    "answer_shape": {
        "columns": [{"name": "地区名称", "mention_ids": ["m1"]}],
        "rows": "one",
        "order": None,
        "description": "一列：地区名称。按出生日期和性别应该只找到一位客户，所以大概率只有一行。",
    },
    "ambiguities": [
        {"id": "a1", "mention_ids": ["m1", "m5"],
         "question": "“开户的地区”是客户本人登记的地区，还是账户所在的地区？"},
        {"id": "a2", "mention_ids": ["m2"], "question": "库里“女性”是怎么存的：female、F 还是数字？"},
    ],
}

LINK = {
    "summary": "客户、权限、账户、地区四张表依次相连；“女性”在库里存为 'F'，地区名称在 district.A2。",
    "tables": [
        {"name": "client", "columns": [
            {"name": "client_id", "type": "INTEGER", "pk": True, "description": "the unique number", "used": True},
            {"name": "gender", "type": "TEXT", "pk": False, "description": "F：female；M：male", "used": True},
            {"name": "birth_date", "type": "DATE", "pk": False, "description": "birth date", "used": True},
            {"name": "district_id", "type": "INTEGER", "pk": False, "description": "location of branch", "used": False},
        ]},
        {"name": "disp", "columns": [
            {"name": "client_id", "type": "INTEGER", "pk": False, "description": "id number of client", "used": True},
            {"name": "account_id", "type": "INTEGER", "pk": False, "description": "id number of account", "used": True},
        ]},
        {"name": "account", "columns": [
            {"name": "account_id", "type": "INTEGER", "pk": True, "description": "the id of the account", "used": True},
            {"name": "district_id", "type": "INTEGER", "pk": False, "description": "location of branch", "used": True},
        ]},
        {"name": "district", "columns": [
            {"name": "district_id", "type": "INTEGER", "pk": True, "description": "location of branch", "used": True},
            {"name": "A2", "type": "TEXT", "pk": False, "description": "district_name", "used": True},
        ]},
    ],
    "joins": [
        {"id": "j1", "left": {"table": "disp", "column": "client_id"},
         "right": {"table": "client", "column": "client_id"}, "source": "foreign_key"},
        {"id": "j2", "left": {"table": "disp", "column": "account_id"},
         "right": {"table": "account", "column": "account_id"}, "source": "foreign_key"},
        {"id": "j3", "left": {"table": "account", "column": "district_id"},
         "right": {"table": "district", "column": "district_id"}, "source": "foreign_key"},
    ],
    "links": [
        {"mention_id": "m1", "table": "district", "column": "A2", "stored_value": None,
         "evidence": [
             {"kind": "agent", "text": "district 表里只有 A2 是地区名称，其余 A3–A16 是人口、工资等统计。"},
             {"kind": "description", "text": "A2：district_name"},
         ],
         "rejected": [{"table": "district", "column": "district_id", "reason": "这是地区编号，题目要的是名称。"}]},
        {"mention_id": "m2", "table": "client", "column": "gender", "stored_value": "F",
         "evidence": [
             {"kind": "description", "text": "gender：F：female；M：male"},
             {"kind": "sample", "text": "该列只有两种取值", "values": [{"value": "M", "count": 2724},
                                                               {"value": "F", "count": 2645}]},
             {"kind": "count", "text": "库中 gender = 'F' 的有 2645 行"},
         ],
         "rejected": []},
        {"mention_id": "m3", "table": "client", "column": None, "stored_value": None,
         "evidence": [{"kind": "agent", "text": "client 表每行是一位客户，有性别和出生日期。"}],
         "rejected": []},
        {"mention_id": "m4", "table": "client", "column": "birth_date", "stored_value": "1976-01-29",
         "evidence": [
             {"kind": "agent", "text": "抽样看到日期存为 YYYY-MM-DD 文本，可以直接等值比较。"},
             {"kind": "count", "text": "库中 birth_date = '1976-01-29' 的有 2 行（一男一女）"},
         ],
         "rejected": []},
        {"mention_id": "m5", "table": "account", "column": "district_id", "stored_value": None,
         "evidence": [
             {"kind": "agent", "text": "题目问的是“开户”的地区，应取账户自己的地区；客户和账户之间要经过 disp 表。"},
             {"kind": "description", "text": "account.district_id：location of branch"},
         ],
         "rejected": [{"table": "client", "column": "district_id",
                       "reason": "这是客户登记的分行地区，不是账户的开户地区。这位客户两者恰好都是 31，但含义不同。"}]},
    ],
    "resolutions": [
        {"ambiguity_id": "a1", "answer": "取账户的地区 account.district_id，经 disp 表把客户连到账户。"},
        {"ambiguity_id": "a2", "answer": "库里存为 'F'。"},
    ],
}

PLAN = {
    "summary": "从客户表出发，经 disp、account 连到 district；按性别和出生日期过滤，输出去重后的地区名。",
    "clauses": [
        {"id": "c1", "kind": "from", "sql": "FROM client AS c", "explain": "从客户表出发，先找到这位客户。",
         "mention_ids": ["m3"]},
        {"id": "c2", "kind": "join", "sql": "JOIN disp AS x ON x.client_id = c.client_id",
         "explain": "通过 disp 找到客户名下的账户。", "mention_ids": ["m5"]},
        {"id": "c3", "kind": "join", "sql": "JOIN account AS a ON a.account_id = x.account_id",
         "explain": "取到账户本身。", "mention_ids": ["m5"]},
        {"id": "c4", "kind": "join", "sql": "JOIN district AS d ON d.district_id = a.district_id",
         "explain": "用账户的开户地区关联地区表。", "mention_ids": ["m1", "m5"]},
        {"id": "c5", "kind": "filter", "sql": "c.gender = 'F'", "explain": "只要女性客户。",
         "mention_ids": ["m2"]},
        {"id": "c6", "kind": "filter", "sql": "c.birth_date = '1976-01-29'", "explain": "出生日期正好是这一天。",
         "mention_ids": ["m4"]},
        {"id": "c7", "kind": "select", "sql": "d.A2", "explain": "输出地区名称。", "mention_ids": ["m1"]},
        {"id": "c8", "kind": "distinct", "sql": "DISTINCT",
         "explain": "一位客户可能有多个账户，去重以免同一地区出现多次。", "mention_ids": []},
    ],
}

PARTS = [
    ("SELECT ", []), ("DISTINCT", ["c8"]), (" ", []), ("d.A2", ["c7"]), ("\n", []),
    ("FROM client AS c", ["c1"]), ("\n", []),
    ("JOIN disp AS x ON x.client_id = c.client_id", ["c2"]), ("\n", []),
    ("JOIN account AS a ON a.account_id = x.account_id", ["c3"]), ("\n", []),
    ("JOIN district AS d ON d.district_id = a.district_id", ["c4"]), ("\n", []),
    ("WHERE ", []), ("c.gender = 'F'", ["c5"]), (" AND ", []), ("c.birth_date = '1976-01-29'", ["c6"]),
]
SQL = "".join(text for text, _ in PARTS)
GOLD_SQL = ("SELECT DISTINCT d.A2 FROM client AS c JOIN disp AS x ON x.client_id = c.client_id "
            "JOIN account AS a ON a.account_id = x.account_id JOIN district AS d ON d.district_id = a.district_id "
            "WHERE c.gender = 'F' AND c.birth_date = '1976-01-29' ORDER BY d.A2")
RESULT = {"columns": ["A2"], "rows": [["Tachov"]], "row_count": 1, "truncated": False, "elapsed_ms": 6,
          "error": None}

SQL_STAGE = {
    "summary": "SQL 执行成功，返回 1 行：Tachov，与标准答案一致。",
    "sql": SQL,
    "parts": [{"text": t, "clause_ids": ids} for t, ids in PARTS],
    "attempts": [{"sql": SQL, "outcome": "ok", "note": "第一次执行即返回 1 行：Tachov。"}],
    "checks": [
        {"text": "执行没有报错，返回 1 行。", "passed": True},
        {"text": "符合性别和出生日期的女性客户只有 1 位（client_id 3339），所以只应有 1 个地区。", "passed": True},
        {"text": "输出只有地区名称一列，和题目要的一致。", "passed": True},
    ],
    "result": RESULT,
    "gold": {"sql": GOLD_SQL, "result": {**RESULT, "elapsed_ms": 5}, "match": True,
             "note": "两边结果行的集合相同。"},
}


def tool(name, summary, detail):
    return {"kind": "tool", "tool": name, "summary": summary, "detail": detail, "ok": True}


TRACES = {
    "parse": [
        tool("read", "读取 Skill 说明 SKILL.md", "path: skill/SKILL.md"),
        tool("read", "读取阶段说明 01-parse-request.md", "path: skill/stages/01-parse-request.md"),
        tool("read", "读取题目 task.md", "path: task.md"),
    ],
    "link": [
        tool("read", "读取阶段说明 02-map-schema-and-values.md", "path: skill/stages/02-map-schema-and-values.md"),
        tool("db_schema", "读取全部表结构", "8 张表：account, card, client, disp, district, loan, order, trans"),
        tool("db_columns", "读列说明：client", "gender: F：female M：male; birth_date: birth date; district_id: location of branch"),
        tool("db_columns", "读列说明：district", "A2 (district_name); A3 (region); A4 (number of inhabitants) …"),
        tool("profile_column", "查看取值分布：client.gender", "M 2724\nF 2645"),
        tool("db_query", "查询：SELECT client_id, gender, birth_date, district_id FROM client WHERE birth_date = '1976-01-29'",
             "client_id | gender | birth_date | district_id\n1290 | M | 1976-01-29 | 35\n3339 | F | 1976-01-29 | 31"),
        tool("db_query", "查询：这位客户名下的账户及其地区",
             "SELECT x.disp_id, x.account_id, x.type, a.district_id FROM client c JOIN disp x … WHERE c.birth_date = '1976-01-29'\n"
             "→ (1290, 1075, OWNER, 35), (3339, 2766, OWNER, 31)"),
    ],
    "plan": [
        tool("read", "读取阶段说明 03-construct-query.md", "path: skill/stages/03-construct-query.md"),
    ],
    "sql": [
        tool("read", "读取阶段说明 04-validate-result.md", "path: skill/stages/04-validate-result.md"),
        tool("db_query", "执行候选 SQL", SQL + "\n→ A2: Tachov（1 行）"),
    ],
}

STAGE_MS = {"parse": 9200, "link": 31500, "plan": 12800, "sql": 15400}


def events():
    seq = 0

    def ev(kind, **fields):
        nonlocal seq
        seq += 1
        return {"type": kind, "run_id": RUN_ID, "seq": seq, **fields}

    yield ev("run_started", task=TASK, mode="fixture", model=None)
    for stage, data in (("parse", PARSE), ("link", LINK), ("plan", PLAN), ("sql", SQL_STAGE)):
        yield ev("stage_started", stage=stage)
        for step in TRACES[stage]:
            yield ev("stage_trace", stage=stage, step=step)
        yield ev("stage_completed", stage=stage, elapsed_ms=STAGE_MS[stage], data=data)
    yield ev("run_finished", status="completed", elapsed_ms=sum(STAGE_MS.values()),
             usage={"input_tokens": 0, "output_tokens": 0, "requests": 0})


def main():
    payloads = {"1_parse.json": (PARSE, "ParsePayload"), "2_link.json": (LINK, "LinkPayload"),
                "3_plan.json": (PLAN, "PlanPayload"), "4_sql.json": (SQL_STAGE, "SqlPayload")}
    for name, (data, definition) in payloads.items():
        check(data, definition)
        (OUT / name).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = []
    for event in events():
        check(event, "RunEvent")
        lines.append(json.dumps(event, ensure_ascii=False))
    (OUT / "demo_run.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    questions = {"questions": [{"id": TASK["question_id"], "split": "test", "db_id": TASK["db_id"],
                                "question": QUESTION, "evidence": "", "difficulty": "simple"}],
                 "databases": ["financial"]}
    check(questions, "QuestionList")
    (OUT / "questions.json").write_text(json.dumps(questions, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {len(payloads)} stage files, demo_run.jsonl ({len(lines)} events), questions.json")


if __name__ == "__main__":
    main()
