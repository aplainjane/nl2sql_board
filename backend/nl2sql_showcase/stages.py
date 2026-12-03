"""The four stages: what the model is asked in each turn, and how its answer becomes the contract payload.

One Pi session runs all four turns, so each stage sees what the earlier ones found. The model works from
the bundled skill (backend/skill, a copy of schema-grounded-sql-querying) and answers each turn with one
JSON object inside <stage_output>; the backend then fills in what it can check itself (positions in the
question, column types and descriptions, row counts, the executed result, the comparison with the gold SQL).
"""

import json
import re

from . import bird

AUDIENCE = ("Text meant for the audience (summary, label, explain, reason, question, answer, note, text) must be "
            "short, plain Simplified Chinese. Keep SQL, table names, column names and stored values exactly as they are.")

INTRO = f"""You are solving the question in task.md for a live audience that watches each stage as it finishes.
Read skill/SKILL.md first. We go one stage at a time: in each turn do only the stage asked, then stop.
End every turn with exactly one JSON object wrapped as <stage_output>{{...}}</stage_output> and nothing after it.
{AUDIENCE}
"""

PROMPTS = {
    "parse": INTRO + """
## Stage 1 of 4: parse the request
Read skill/stages/01-parse-request.md and follow it. Do not query the database in this stage.
Pick out every phrase of the question that will matter for SQL. `text` must be copied character for character
from the question. kind is one of: entity, attribute, value, time, condition, aggregate, order, limit.
List what is unclear and must be checked against the data in `ambiguities`.

<stage_output>{"summary": "一句话说明题目要什么",
 "mentions": [{"id": "m1", "text": "<exact phrase>", "kind": "value", "label": "性别 = 女"}],
 "answer_shape": {"columns": [{"name": "地区名称", "mention_ids": ["m1"]}], "rows": "one|few|many|unknown",
                  "order": null, "description": "答案的样子"},
 "ambiguities": [{"id": "a1", "mention_ids": ["m2"], "question": "需要确认的地方"}]}</stage_output>
""",
    "link": """## Stage 2 of 4: map schema and values
Read skill/stages/02-map-schema-and-values.md and follow it, using db_schema, db_columns, db_query and profile_column.
Map every mention from stage 1 to a table (and column when it is one). For a value, give the literal exactly as it is
stored. When you considered another table or column and chose against it, list it in `rejected` with the reason;
this is what the audience most wants to see. Answer each ambiguity from stage 1 in `resolutions`.
`tables` lists only the tables the query will use, each with the columns it will use (including join keys).
`joins` lists the join path as "table.column" pairs.

<stage_output>{"summary": "一句话",
 "tables": [{"name": "client", "columns": ["client_id", "gender"]}],
 "joins": [{"left": "disp.client_id", "right": "client.client_id"}],
 "links": [{"mention_id": "m2", "table": "client", "column": "gender", "stored_value": "F",
            "reason": "为什么这样对应", "rejected": [{"table": "t", "column": "c", "reason": "为什么不选"}]}],
 "resolutions": [{"ambiguity_id": "a1", "answer": "结论"}]}</stage_output>
""",
    "plan": """## Stage 3 of 4: build the query conditions
Read skill/stages/03-construct-query.md and follow its steps 1 to 5 as a plan. Do not write the whole SQL yet.
Break the query into clauses in SQL reading order. kind is one of: from, join, filter, group, aggregate, having,
select, distinct, order, limit. `sql` is the exact SQL fragment for that clause (for filter: just the condition,
without WHERE). `mention_ids` says which phrases of the question the clause comes from.

<stage_output>{"summary": "一句话",
 "clauses": [{"id": "c1", "kind": "filter", "sql": "c.gender = 'F'", "explain": "只要女性客户", "mention_ids": ["m2"]}]}</stage_output>
""",
    "sql": """## Stage 4 of 4: write, run and check the SQL
Assemble one SQLite query from your clauses, run it with db_query, then check it as skill/stages/04-validate-result.md
says. If it fails, returns nothing, or looks wrong, fix it and run it again.
Give the final SQL as `parts`: consecutive pieces whose texts joined together are exactly the final SQL, each tagged
with the clause ids from stage 3 it implements (keywords and spaces between clauses get []).
List every version you ran in `attempts` (outcome: ok, error, empty or suspicious) and what you checked in `checks`.

<stage_output>{"summary": "一句话",
 "parts": [{"text": "SELECT ", "clause_ids": []}, {"text": "d.A2", "clause_ids": ["c7"]}],
 "attempts": [{"sql": "...", "outcome": "ok", "note": "返回 1 行"}],
 "checks": [{"text": "检查了什么", "passed": true}]}</stage_output>
""",
}

RETRY = ("Your <stage_output> could not be used: {error}. Reply again with only the corrected "
         "<stage_output>{{...}}</stage_output>, same stage, nothing else.")


class StageOutputError(ValueError):
    pass


def extract(answer: str) -> dict:
    found = re.findall(r"<stage_output>(.*?)</stage_output>", answer or "", flags=re.S)
    if not found:
        raise StageOutputError("no <stage_output>...</stage_output> in the answer")
    text = found[-1].strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise StageOutputError(f"not valid JSON ({exc})") from exc
    if not isinstance(data, dict):
        raise StageOutputError("the JSON must be an object")
    return data


def _s(v, default="") -> str:
    return v.strip() if isinstance(v, str) else default


def _ids(v) -> list[str]:
    return [x for x in v if isinstance(x, str)] if isinstance(v, list) else []


def _need(data: dict, key: str, kind=list):
    value = data.get(key)
    if not isinstance(value, kind):
        raise StageOutputError(f"`{key}` must be a {'list' if kind is list else 'object'}")
    return value


# ---- stage 1 ----------------------------------------------------------------------------------------------

KINDS = {"entity", "attribute", "value", "time", "condition", "aggregate", "order", "limit"}


def locate(question: str, text: str, taken: list[tuple[int, int]]) -> tuple[int | None, int | None]:
    """Where `text` sits in the question: the first occurrence not overlapping an earlier mention, any case."""
    if not text:
        return None, None
    low, needle = question.lower(), text.lower()
    start = low.find(needle)
    first = start
    while start != -1:
        end = start + len(text)
        if not any(s < end and start < e for s, e in taken):
            return start, end
        start = low.find(needle, start + 1)
    return (first, first + len(text)) if first != -1 else (None, None)


def parse_payload(raw: dict, question: str) -> dict:
    mentions, taken = [], []
    for i, m in enumerate(_need(raw, "mentions")):
        if not isinstance(m, dict) or not _s(m.get("text")):
            continue
        text = _s(m["text"])
        start, end = locate(question, text, taken)
        if start is not None:
            taken.append((start, end))
            text = question[start:end]
        kind = m.get("kind") if m.get("kind") in KINDS else "entity"
        mentions.append({"id": _s(m.get("id")) or f"m{i + 1}", "text": text, "start": start, "end": end,
                         "kind": kind, "label": _s(m.get("label"), text)})
    if not mentions:
        raise StageOutputError("`mentions` is empty")
    shape = raw.get("answer_shape") if isinstance(raw.get("answer_shape"), dict) else {}
    rows = shape.get("rows") if shape.get("rows") in ("one", "few", "many", "unknown") else "unknown"
    return {
        "summary": _s(raw.get("summary")),
        "question": question,
        "mentions": mentions,
        "answer_shape": {
            "columns": [{"name": _s(c.get("name")), "mention_ids": _ids(c.get("mention_ids"))}
                        for c in shape.get("columns") or [] if isinstance(c, dict)],
            "rows": rows,
            "order": _s(shape.get("order")) or None,
            "description": _s(shape.get("description")),
        },
        "ambiguities": [{"id": _s(a.get("id")) or f"a{i + 1}", "mention_ids": _ids(a.get("mention_ids")),
                         "question": _s(a.get("question"))}
                        for i, a in enumerate(raw.get("ambiguities") or []) if isinstance(a, dict)],
    }


# ---- stage 2 ----------------------------------------------------------------------------------------------

def _split_ref(ref) -> tuple[str, str] | None:
    if isinstance(ref, dict):
        return (_s(ref.get("table")), _s(ref.get("column"))) if ref.get("table") and ref.get("column") else None
    if isinstance(ref, str) and "." in ref:
        t, _, c = ref.strip().strip("`\"").partition(".")
        return t.strip("`\""), c.strip("`\"")
    return None


def link_payload(raw: dict, db_path) -> dict:
    info = bird.table_info(db_path)
    by_lower = {name.lower(): name for name in info}

    def table_name(t: str) -> str | None:
        return by_lower.get((t or "").lower())

    def column_name(t: str, c: str) -> str | None:
        for col in info[t]["columns"]:
            if col["name"].lower() == (c or "").lower():
                return col["name"]
        return None

    used: dict[str, set[str]] = {}   # table -> columns the query uses
    shown: dict[str, set[str]] = {}  # table -> columns drawn grey (rejected candidates)
    for t in _need(raw, "tables"):
        name = table_name(_s(t.get("name")) if isinstance(t, dict) else _s(t))
        if name:
            used.setdefault(name, set())
            for c in (t.get("columns") or []) if isinstance(t, dict) else []:
                col = column_name(name, c if isinstance(c, str) else _s((c or {}).get("name")))
                if col:
                    used[name].add(col)

    joins = []
    for j in raw.get("joins") or []:
        if not isinstance(j, dict):
            continue
        left, right = _split_ref(j.get("left")), _split_ref(j.get("right"))
        if not left or not right:
            continue
        lt, rt = table_name(left[0]), table_name(right[0])
        if not lt or not rt:
            continue
        lc, rc = column_name(lt, left[1]), column_name(rt, right[1])
        if not lc or not rc:
            continue
        fk = any((f["ref_table"].lower() == rt.lower() and f["column"] == lc and (f["ref_column"] or rc) == rc)
                 for f in info[lt]["fks"]) or \
            any((f["ref_table"].lower() == lt.lower() and f["column"] == rc and (f["ref_column"] or lc) == lc)
                for f in info[rt]["fks"])
        for t, c in ((lt, lc), (rt, rc)):
            used.setdefault(t, set()).add(c)
        joins.append({"id": f"j{len(joins) + 1}", "left": {"table": lt, "column": lc},
                      "right": {"table": rt, "column": rc}, "source": "foreign_key" if fk else "inferred"})

    links = []
    for l in _need(raw, "links"):
        if not isinstance(l, dict):
            continue
        t = table_name(_s(l.get("table")))
        if not t:
            continue
        c = column_name(t, _s(l.get("column"))) if l.get("column") else None
        used.setdefault(t, set())
        if c:
            used[t].add(c)
        value = l.get("stored_value")
        value = value if isinstance(value, (str, int, float)) and not isinstance(value, bool) else None
        evidence = [{"kind": "agent", "text": _s(l.get("reason"))}] if _s(l.get("reason")) else []
        if c:
            desc = bird.column_descriptions(db_path, t).get(c.lower())
            if desc:
                evidence.append({"kind": "description", "text": f"{c}：{desc}"})
            evidence += bird.value_evidence(db_path, t, c, value)
        rejected = []
        for r in l.get("rejected") or []:
            if not isinstance(r, dict):
                continue
            rt = table_name(_s(r.get("table"))) or _s(r.get("table"))
            rc = (column_name(rt, _s(r.get("column"))) if rt in info else None) or (_s(r.get("column")) or None)
            if rt in info:
                shown.setdefault(rt, set())
                if rc and column_name(rt, rc):
                    shown[rt].add(rc)
            rejected.append({"table": rt, "column": rc, "reason": _s(r.get("reason"))})
        links.append({"mention_id": _s(l.get("mention_id")), "table": t, "column": c, "stored_value": value,
                      "evidence": evidence, "rejected": rejected})
    if not links:
        raise StageOutputError("`links` is empty or names no real table")

    tables = []
    for name in list(used) + [t for t in shown if t not in used]:
        descs = bird.column_descriptions(db_path, name)
        keep = used.get(name, set()) | shown.get(name, set())
        columns = [{"name": col["name"], "type": col["type"], "pk": col["pk"],
                    "description": descs.get(col["name"].lower()), "used": col["name"] in used.get(name, set())}
                   for col in info[name]["columns"] if col["name"] in keep]
        tables.append({"name": name, "columns": columns})
    return {
        "summary": _s(raw.get("summary")),
        "tables": tables,
        "joins": joins,
        "links": links,
        "resolutions": [{"ambiguity_id": _s(r.get("ambiguity_id")), "answer": _s(r.get("answer"))}
                        for r in raw.get("resolutions") or [] if isinstance(r, dict)],
    }


# ---- stage 3 ----------------------------------------------------------------------------------------------

CLAUSES = {"from", "join", "filter", "group", "aggregate", "having", "select", "distinct", "order", "limit"}


def plan_payload(raw: dict) -> dict:
    clauses = []
    for i, c in enumerate(_need(raw, "clauses")):
        if not isinstance(c, dict) or not _s(c.get("sql")):
            continue
        kind = c.get("kind") if c.get("kind") in CLAUSES else "filter"
        clauses.append({"id": _s(c.get("id")) or f"c{i + 1}", "kind": kind, "sql": _s(c.get("sql")),
                        "explain": _s(c.get("explain")), "mention_ids": _ids(c.get("mention_ids"))})
    if not clauses:
        raise StageOutputError("`clauses` is empty")
    return {"summary": _s(raw.get("summary")), "clauses": clauses}


# ---- stage 4 ----------------------------------------------------------------------------------------------

OUTCOMES = {"ok", "error", "empty", "suspicious"}


def sql_payload(raw: dict, db_path, gold_sql: str | None) -> dict:
    parts = [{"text": p["text"], "clause_ids": _ids(p.get("clause_ids"))}
             for p in raw.get("parts") or [] if isinstance(p, dict) and isinstance(p.get("text"), str)]
    sql = "".join(p["text"] for p in parts).strip()
    if not sql and _s(raw.get("sql")):
        sql = _s(raw["sql"])
        parts = [{"text": sql, "clause_ids": []}]
    if not sql:
        raise StageOutputError("`parts` is empty: give the final SQL as parts")
    result = bird.execute(db_path, sql)
    rows = result.pop("_all")
    gold = None
    if gold_sql:
        gold_result = bird.execute(db_path, gold_sql)
        gold_rows = gold_result.pop("_all")
        match = result["error"] is None and gold_result["error"] is None and bird.same_result(rows, gold_rows)
        if result["error"]:
            note = "模型的 SQL 执行出错，无法比较。"
        elif match:
            note = "两边结果行的集合相同。"
        else:
            note = f"结果不同：模型 {result['row_count']} 行，标准答案 {gold_result['row_count']} 行。"
        gold = {"sql": gold_sql, "result": gold_result, "match": match, "note": note}
    return {
        "summary": _s(raw.get("summary")),
        "sql": "".join(p["text"] for p in parts),
        "parts": parts,
        "attempts": [{"sql": _s(a.get("sql")), "outcome": a.get("outcome") if a.get("outcome") in OUTCOMES
                      else ("ok" if a.get("outcome") is None else "suspicious"),
                      "note": _s(a.get("note"))}
                     for a in raw.get("attempts") or [] if isinstance(a, dict) and _s(a.get("sql"))],
        "checks": [{"text": _s(c.get("text")), "passed": c.get("passed") is True}
                   for c in raw.get("checks") or [] if isinstance(c, dict) and _s(c.get("text"))],
        "result": result,
        "gold": gold,
    }


# ---- process records --------------------------------------------------------------------------------------

def _clip(text: str, n: int) -> str:
    text = text if isinstance(text, str) else json.dumps(text, ensure_ascii=False, default=str)
    return text if len(text) <= n else text[:n] + f" …（共 {len(text)} 字）"


def tool_step(name: str, args: dict, result_text: str, is_error: bool) -> dict:
    args = args or {}
    one_line = lambda s: " ".join(str(s).split())  # noqa: E731
    if name == "read":
        summary = f"读取 {args.get('path') or args.get('file_path') or ''}"
    elif name == "db_schema":
        summary = "读取全部表结构"
    elif name == "db_columns":
        summary = f"读列说明：{args.get('table', '')}"
    elif name == "profile_column":
        summary = f"查看取值分布：{args.get('table', '')}.{args.get('column', '')}"
    elif name == "db_query":
        summary = "查询：" + _clip(one_line(args.get("sql", "")), 160)
    elif name == "ls":
        summary = f"列出目录 {args.get('path') or '.'}"
    else:
        summary = f"{name}"
    detail = _clip(json.dumps(args, ensure_ascii=False, indent=1), 1200) + "\n→ " + _clip(result_text or "", 2000)
    return {"kind": "tool", "tool": name, "summary": summary, "detail": detail, "ok": not is_error}
