"""BIRD questions and read-only database access.

Questions come from the Skill Repository split folder (train/holdout/test .jsonl plus split_manifest.json,
whose "databases" field names the folder of SQLite databases). Nothing here writes to that data.
"""

import csv
import io
import json
from pathlib import Path
import sqlite3
import time

from .config import Settings

QUERY_SECONDS = 30


class Bird:
    def __init__(self, settings: Settings):
        self.split_dir = settings.split_dir
        self.root = settings.databases
        self.items: dict[str, dict] = {}
        self.problem: str | None = None
        try:
            self._load()
        except (OSError, ValueError, KeyError) as exc:
            self.problem = f"读不到 BIRD 数据：{exc}"

    def _load(self):
        if self.split_dir is None:
            raise ValueError("config.toml 里没有填 data.split_dir")
        if self.root is None:
            manifest = json.loads((self.split_dir / "split_manifest.json").read_text(encoding="utf-8"))
            self.root = Path(manifest["databases"])
        for split in ("train", "holdout", "test"):
            path = self.split_dir / f"{split}.jsonl"
            if not path.is_file():
                continue
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    item = json.loads(line)
                    self.items[item["id"]] = {**item, "split": split}
        if not self.items:
            raise ValueError(f"{self.split_dir} 下没有题目")

    def databases(self) -> list[str]:
        if not self.root or not self.root.is_dir():
            return []
        return sorted(p.name for p in self.root.iterdir() if (p / f"{p.name}.sqlite").is_file())

    def questions(self) -> list[dict]:
        order = {"train": 0, "holdout": 1, "test": 2}
        items = sorted(self.items.values(), key=lambda i: (order.get(i["split"], 9), int(i["id"].rsplit("-", 1)[-1])
                                                           if i["id"].rsplit("-", 1)[-1].isdigit() else 0))
        return [{"id": i["id"], "split": i["split"], "db_id": i["db_id"], "question": i["question"],
                 "evidence": i.get("evidence") or "", "difficulty": i.get("difficulty")} for i in items]

    def db_path(self, db_id: str) -> Path:
        if db_id not in self.databases():
            raise ValueError(f"没有这个数据库：{db_id}")
        return self.root / db_id / f"{db_id}.sqlite"


def connect(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"{Path(db_path).resolve().as_uri()}?mode=ro", uri=True, check_same_thread=False)
    conn.execute("PRAGMA query_only = ON")
    return conn


def execute(db_path: Path, sql: str, show: int = 50) -> dict:
    """Run one query; keep the first `show` rows for display and count all of them (for comparison)."""
    conn = connect(db_path)
    deadline = time.monotonic() + QUERY_SECONDS
    conn.set_progress_handler(lambda: int(time.monotonic() > deadline), 10000)
    started = time.monotonic()
    try:
        cursor = conn.execute(sql)
        columns = [d[0] for d in cursor.description] if cursor.description else []
        rows = [list(r) for r in cursor.fetchall()]
        error = None
    except sqlite3.Error as exc:
        columns, rows = [], []
        error = f"查询超过 {QUERY_SECONDS} 秒" if time.monotonic() > deadline else str(exc)
    finally:
        conn.close()
    shown = [[_cell(v) for v in r] for r in rows[:show]]
    return {"columns": columns, "rows": shown, "row_count": len(rows), "truncated": len(rows) > show,
            "elapsed_ms": int((time.monotonic() - started) * 1000), "error": error, "_all": rows}


def _cell(v):
    if isinstance(v, bytes):
        return f"<{len(v)} bytes>"
    if isinstance(v, float) and v != v:
        return None
    return v


def same_result(a: list, b: list) -> bool:
    """BIRD's rule: the two queries return the same set of rows."""
    return set(map(tuple, a)) == set(map(tuple, b))


def table_info(db_path: Path) -> dict[str, dict]:
    """Columns (type, pk) and foreign keys of every table."""
    conn = connect(db_path)
    try:
        names = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        out = {}
        for name in names:
            q = name.replace('"', '""')
            cols = [{"name": r[1], "type": r[2] or "", "pk": bool(r[5])}
                    for r in conn.execute(f'PRAGMA table_info("{q}")')]
            fks = [{"column": r[3], "ref_table": r[2], "ref_column": r[4]}
                   for r in conn.execute(f'PRAGMA foreign_key_list("{q}")')]
            out[name] = {"columns": cols, "fks": fks}
        return out
    finally:
        conn.close()


def column_descriptions(db_path: Path, table: str) -> dict[str, str]:
    folder = Path(db_path).parent / "database_description"
    match = next((p for p in folder.glob("*.csv") if p.stem.lower() == table.lower()), None) \
        if folder.is_dir() else None
    if match is None:
        return {}
    text = match.read_bytes().decode("utf-8", errors="replace").lstrip("﻿")
    out = {}
    for row in csv.DictReader(io.StringIO(text)):
        row = {(k or "").strip(): (v or "").strip() for k, v in row.items()}
        name = row.get("original_column_name", "")
        parts = [p for p in (row.get("column_description") or row.get("column_name"),
                             row.get("value_description")) if p]
        if name:
            out[name.lower()] = "；".join(" ".join(p.split()) for p in parts)[:300] or None
    return out


def value_evidence(db_path: Path, table: str, column: str, value) -> list[dict]:
    """Facts the backend checks itself: how many rows hold the value, and the column's values when few."""
    t, c = table.replace('"', '""'), column.replace('"', '""')
    conn = connect(db_path)
    deadline = time.monotonic() + 10
    conn.set_progress_handler(lambda: int(time.monotonic() > deadline), 10000)
    out = []
    try:
        distinct = conn.execute(f'SELECT COUNT(*) FROM (SELECT DISTINCT "{c}" FROM "{t}" LIMIT 13)').fetchone()[0]
        if distinct <= 12:
            values = conn.execute(f'SELECT "{c}", COUNT(*) FROM "{t}" GROUP BY "{c}" ORDER BY 2 DESC').fetchall()
            out.append({"kind": "sample", "text": f"该列共有 {len(values)} 种取值",
                        "values": [{"value": _cell(v), "count": n} for v, n in values]})
        if value is not None:
            n = conn.execute(f'SELECT COUNT(*) FROM "{t}" WHERE "{c}" = ?', (value,)).fetchone()[0]
            shown = f"'{value}'" if isinstance(value, str) else str(value)
            out.append({"kind": "count", "text": f"库中 {column} = {shown} 的有 {n} 行" if n
                        else f"库中找不到 {column} = {shown}（0 行），这个取值可能不对"})
    except sqlite3.Error:
        pass
    finally:
        conn.close()
    return out
