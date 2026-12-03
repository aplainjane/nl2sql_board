"""One run: four Pi turns in one session, each turned into contract events as soon as it finishes.

The model is driven exactly as in Skill Repository: backend/vendor/executor is an unchanged copy of its
executor package (Pi over JSONL RPC, the environment's db_* tools plus the skill's own tools).
"""

from dataclasses import dataclass
from datetime import datetime
import shutil
import sys
import threading
import time
from pathlib import Path
from typing import Callable
from uuid import uuid4

from . import contract, stages
from .config import ROOT, Settings

sys.path.insert(0, str(ROOT / "backend" / "vendor"))
from executor import ExecutorConfig, PiExecutor  # noqa: E402

SKILL = ROOT / "backend" / "skill"
ENV_TOOLS = ROOT / "backend" / "env"
ORDER = ("parse", "link", "plan", "sql")


@dataclass
class RunRequest:
    task: dict          # contract Task
    db_path: Path
    gold_sql: str | None


class Run:
    def __init__(self, settings: Settings, request: RunRequest, emit: Callable[[dict], None]):
        self.settings = settings
        self.request = request
        self._emit = emit
        self.run_id = datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid4().hex[:6]
        self.seq = 0
        self.cancelled = threading.Event()
        self.executor: PiExecutor | None = None
        self.stage: str | None = None
        self._calls: dict[str, dict] = {}

    def emit(self, kind: str, **fields):
        """Every event is checked against the contract before it leaves; a bad one raises ContractError."""
        event = {"type": kind, "run_id": self.run_id, "seq": self.seq + 1, **fields}
        contract.check(event, "RunEvent")
        self.seq += 1
        self._emit(event)

    def cancel(self):
        self.cancelled.set()
        executor = self.executor
        if executor is not None:
            try:
                executor.close()
            except Exception:
                pass

    # Pi events -> process records of the current stage
    def on_event(self, event: str, data: dict):
        if event != "pi_event" or self.stage is None:
            return
        record = data.get("record") or {}
        kind = record.get("type")
        if kind == "tool_execution_start":
            self._calls[record.get("toolCallId", "")] = record.get("args") or {}
        elif kind == "tool_execution_end":
            args = self._calls.pop(record.get("toolCallId", ""), {})
            content = (record.get("result") or {}).get("content") or []
            text = "\n".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
            self.emit("stage_trace", stage=self.stage,
                      step=stages.tool_step(record.get("toolName", ""), args, text, bool(record.get("isError"))))
        elif kind == "message_end":
            message = record.get("message") or {}
            if message.get("role") != "assistant":
                return
            thought = "\n".join(b.get("thinking", "") for b in message.get("content") or []
                                if isinstance(b, dict) and b.get("type") == "thinking").strip()
            if thought:
                first = thought.splitlines()[0]
                self.emit("stage_trace", stage=self.stage, step={
                    "kind": "thinking", "tool": None, "summary": "思考：" + stages._clip(first, 120),
                    "detail": stages._clip(thought, 4000), "ok": True})

    def _workspace(self) -> Path:
        ws = self.settings.work_dir / self.run_id
        ws.mkdir(parents=True)
        shutil.copytree(SKILL, ws / "skill")
        t = self.request.task
        (ws / "task.md").write_text(
            f"## Question\n{t['question']}\n\n## Evidence\n{t['evidence'] or '(none)'}\n\n"
            f"## Database\n{t['db_id']} (SQLite, read-only, reachable only through the db_* tools)\n",
            encoding="utf-8")
        return ws

    def _config(self, ws: Path) -> ExecutorConfig:
        s = self.settings
        return ExecutorConfig(
            workspace=ws, model=s.model, api_key=s.api_key, base_url=s.base_url, thinking=s.thinking,
            max_steps=s.max_steps, timeout=s.stage_timeout, allow_shell=False, debug=True,
            trace_dir=ws / ".trace", pi_dir=s.pi_dir, node_path=s.node_path, skill_dir=ws / "skill",
            env_tools=ENV_TOOLS, tool_context={"db_path": str(self.request.db_path)}, read_only=True)

    def _ask(self, stage: str) -> tuple[dict, object]:
        """One stage turn; one retry when the answer is not usable JSON for this stage."""
        prompt = stages.PROMPTS[stage]
        for attempt in range(2):
            result = self.executor.run(prompt)
            if self.cancelled.is_set():
                raise InterruptedError
            if result.status != "completed":
                raise RuntimeError(f"模型没有正常结束（{result.status}）：{result.answer}")
            try:
                raw = stages.extract(result.answer)
                return self._payload(stage, raw), result
            except (stages.StageOutputError, KeyError, TypeError) as exc:
                if attempt == 1:
                    raise RuntimeError(f"模型的输出格式不对：{exc}") from exc
                self.emit("stage_trace", stage=stage, step={
                    "kind": "note", "tool": None, "summary": "输出格式不对，请模型重新给出",
                    "detail": str(exc), "ok": False})
                prompt = stages.RETRY.format(error=exc)
        raise AssertionError("unreachable")

    def _payload(self, stage: str, raw: dict) -> dict:
        r = self.request
        if stage == "parse":
            return stages.parse_payload(raw, r.task["question"])
        if stage == "link":
            return stages.link_payload(raw, r.db_path)
        if stage == "plan":
            return stages.plan_payload(raw)
        return stages.sql_payload(raw, r.db_path, r.gold_sql)

    def run(self):
        started = time.monotonic()
        usage = {"input_tokens": 0, "output_tokens": 0, "requests": 0}
        status = "completed"
        self.emit("run_started", task=self.request.task, mode="live", model=self.settings.model)
        ws = self._workspace()
        try:
            self.executor = PiExecutor(self._config(ws), on_event=self.on_event)
            for stage in ORDER:
                if self.cancelled.is_set():
                    status = "cancelled"
                    break
                self.stage = stage
                self.emit("stage_started", stage=stage)
                t0 = time.monotonic()
                try:
                    data, result = self._ask(stage)
                    self.emit("stage_completed", stage=stage, elapsed_ms=int((time.monotonic() - t0) * 1000),
                              data=data)
                except InterruptedError:
                    status = "cancelled"
                    break
                except Exception as exc:  # the page shows why, and the run stops here
                    if self.cancelled.is_set():
                        status = "cancelled"
                        break
                    error = str(exc) or type(exc).__name__
                    if isinstance(exc, contract.ContractError):
                        error = "后端整理出的数据不符合接口契约：" + error
                    self.emit("stage_failed", stage=stage, error=error)
                    status = "failed"
                    break
                u = result.usage
                usage = {"input_tokens": usage["input_tokens"] + u.input_tokens,
                         "output_tokens": usage["output_tokens"] + u.output_tokens,
                         "requests": usage["requests"] + u.requests}
        finally:
            self.stage = None
            if self.executor is not None:
                self.executor.close()
            self.emit("run_finished", status=status, elapsed_ms=int((time.monotonic() - started) * 1000),
                      usage=usage)
