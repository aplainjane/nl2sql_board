"""Append-only execution evidence, one JSON event per line."""

from datetime import datetime, timezone
import json
from pathlib import Path
from uuid import uuid4


class Trace:
    def __init__(self, directory: Path):
        directory.mkdir(parents=True, exist_ok=True)
        self.run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S") + "-" + uuid4().hex[:10]
        self.path = directory / f"{self.run_id}.jsonl"

    def emit(self, event: str, **data) -> None:
        record = {"time": datetime.now(timezone.utc).isoformat(), "event": event, **data}
        with self.path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(record, ensure_ascii=False) + "\n")


def compact(src: Path, dst: Path) -> Path:
    """Copy a trace jsonl, dropping streaming-delta pi_events (e.g. message_update)."""
    src, dst = Path(src), Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    with src.open(encoding="utf-8") as fin, dst.open("w", encoding="utf-8") as fout:
        for line in fin:
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                fout.write(line)
                continue
            nested = record.get("record") if isinstance(record.get("record"), dict) else {}
            record_type = nested.get("type")
            if (record.get("event") == "pi_event" and record_type
                    and ("_update" in record_type or "delta" in record_type)):
                continue
            fout.write(line)
    return dst
