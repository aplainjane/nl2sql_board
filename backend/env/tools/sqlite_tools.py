"""Read-only SQLite tools. The host passes the database location as context["db_path"]."""

import csv
import io
from pathlib import Path
import sqlite3
import time

QUERY_SECONDS = 30


def _connect(context: dict) -> sqlite3.Connection:
    path = Path(context["db_path"])
    if not path.is_file():
        raise FileNotFoundError(f"database not found: {path}")
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    conn.execute("PRAGMA query_only = ON")
    return conn


def schema(args: dict, context: dict) -> str:
    conn = _connect(context)
    try:
        rows = conn.execute("SELECT name, sql FROM sqlite_master WHERE type = 'table' "
                            "AND sql IS NOT NULL AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall()
    finally:
        conn.close()
    return "\n\n".join(f"{sql};" for _, sql in rows)


def columns(args: dict, context: dict) -> str:
    table = str(args["table"])
    folder = Path(context["db_path"]).parent / "database_description"
    match = next((p for p in folder.glob("*.csv") if p.stem.lower() == table.lower()), None)
    if match is None:
        raise ValueError(f"no column descriptions for table {table!r}")
    text = match.read_bytes().decode("utf-8", errors="replace").lstrip("\ufeff")
    lines = []
    for row in csv.DictReader(io.StringIO(text)):
        row = {(k or "").strip(): (v or "").strip() for k, v in row.items()}
        name = row.get("original_column_name", "")
        alias = row.get("column_name", "")
        parts = [f"- {name}" + (f" ({alias})" if alias and alias != name else "")]
        for key, label in (("column_description", "meaning"), ("data_format", "format"),
                           ("value_description", "values")):
            if row.get(key):
                parts.append(f"{label}: {row[key]}")
        lines.append("; ".join(parts))
    return f"Table {match.stem}:\n" + "\n".join(lines)


def query(args: dict, context: dict) -> dict:
    sql = str(args["sql"]).strip()
    limit = max(1, min(int(args.get("limit") or 20), 200))
    conn = _connect(context)
    deadline = time.monotonic() + QUERY_SECONDS
    conn.set_progress_handler(lambda: int(time.monotonic() > deadline), 10000)
    try:
        cursor = conn.execute(sql)
        names = [d[0] for d in cursor.description] if cursor.description else []
        rows = cursor.fetchmany(limit + 1)
    except sqlite3.OperationalError as exc:
        if time.monotonic() > deadline:
            raise TimeoutError(f"query exceeded {QUERY_SECONDS}s") from exc
        raise
    finally:
        conn.close()
    return {"columns": names, "rows": [list(r) for r in rows[:limit]],
            "truncated": len(rows) > limit}
