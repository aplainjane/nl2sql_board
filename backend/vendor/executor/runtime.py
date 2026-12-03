"""Task adapter around Pi RPC; no locally implemented agent loop or tools."""

from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import sys
import tempfile
import time
from typing import Callable

from . import skill_tools
from .config import ExecutorConfig
from .rpc import PiRPC
from .trace import Trace
from .usage import TokenUsage


@dataclass(frozen=True)
class RunResult:
    status: str
    answer: str
    steps: int
    trace_path: Path | None
    usage: TokenUsage = field(default_factory=TokenUsage)


class PiExecutor:
    def __init__(self, config: ExecutorConfig, *, on_event: Callable | None = None):
        self.config = config
        self.on_event = on_event or (lambda event, data: None)
        self.rpc: PiRPC | None = None
        self._agent_directory: tempfile.TemporaryDirectory | None = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def _start(self, deadline: float):
        if self.rpc is not None:
            return
        # the task environment's tools first (e.g. the database a BIRD task runs on), then the skill's own;
        # a skill tool with an environment tool's name is skipped: a skill cannot replace its environment
        env = skill_tools.load_tools(self.config.env_tools) if self.config.env_tools else ()
        own = skill_tools.load_tools(self.config.skill_dir) if self.config.skill_dir else ()
        taken = {t.name for t in env}
        tools = env + tuple(t for t in own if t.name not in taken)
        env_specs = [t.spec() for t in env]
        command = self.config.source_command(tuple(tool.name for tool in tools))
        self._agent_directory = tempfile.TemporaryDirectory(prefix="executor-pi-")
        directory = Path(self._agent_directory.name)
        (directory / "models.json").write_text(json.dumps(self.config.model_config()), encoding="utf-8")
        (directory / "settings.json").write_text(json.dumps({"retry": {"enabled": True}}), encoding="utf-8")
        env = {**os.environ, "OPENAI_API_KEY": self.config.api_key, "PI_CODING_AGENT_DIR": str(directory),
               "PI_OFFLINE": "1", "PI_SKIP_VERSION_CHECK": "1", "PI_TELEMETRY": "0",
               "EXECUTOR_MAX_STEPS": str(self.config.max_steps)}
        env.pop("EXECUTOR_SKILL_TOOLS", None)
        if tools:
            manifest = directory / "skill-tools.json"
            manifest.write_text(json.dumps({
                "python": sys.executable, "runner": str(Path(skill_tools.__file__).resolve()),
                # every tool also learns the environment's tools, so a skill tool can call them (skill_env.call_env)
                "context": {**(self.config.tool_context or {}), "env_tools": env_specs},
                "tools": [tool.spec() for tool in tools],
            }, ensure_ascii=False, default=str), encoding="utf-8")
            env["EXECUTOR_SKILL_TOOLS"] = str(manifest)
        try:
            self.rpc = PiRPC(command, cwd=self.config.workspace, env=env)
            self.rpc.request("get_state", timeout=min(max(deadline - time.monotonic(), 0), 30))
        except BaseException:
            self.close()
            raise

    def reset(self):
        if self.rpc:
            data = self.rpc.request("new_session")
            if data.get("cancelled"):
                raise RuntimeError("Pi cancelled the session reset")

    def close(self):
        try:
            if self.rpc:
                self.rpc.close()
        finally:
            self.rpc = None
            if self._agent_directory:
                self._agent_directory.cleanup()
                self._agent_directory = None

    def run(self, task: str) -> RunResult:
        if not task.strip():
            raise ValueError("Task must not be empty")
        trace_dir = self.config.trace_dir or self.config.workspace / ".executor" / "runs"
        trace = Trace(trace_dir) if self.config.debug else None

        def emit(event: str, **data):
            if trace:
                trace.emit(event, **data)
            self.on_event(event, data)

        steps = 0
        answer = ""
        stop_reason = None
        error = None
        limited = False
        usage = TokenUsage()
        raw_usage = None
        pending_request = False
        emit("run_started", run_id=trace.run_id if trace else None, backend="pi", model=self.config.model, thinking=self.config.thinking,
             workspace=str(self.config.workspace), pi_dir=str(self.config.pi_dir), task=task,
             trace_path=str(trace.path) if trace else None, max_steps=self.config.max_steps)
        try:
            deadline = time.monotonic() + self.config.timeout
            self._start(deadline)
            request_id = self.rpc.send("prompt", message=task)
            accepted = False
            settled = None
            while not accepted or settled is None:
                record = self.rpc.receive(deadline)
                emit("pi_event", record=record)
                kind = record.get("type")
                if kind == "response" and record.get("id") == request_id:
                    if not record.get("success"):
                        raise RuntimeError(record.get("error", "Pi rejected prompt"))
                    accepted = True
                    if record.get("data", {}).get("disposition") == "handled":
                        raise RuntimeError("Pi handled the prompt without starting a model run")
                elif kind == "message_end" and record.get("message", {}).get("role") == "assistant":
                    message = record["message"]
                    if pending_request:
                        usage = usage.add(message.get("usage") or {}, raw_usage)
                        pending_request, raw_usage = False, None
                    # Pi may emit an aborted continuation without sending another model request.
                    if not limited and message.get("stopReason") != "aborted":
                        steps += 1
                    answer = "\n".join(block["text"] for block in message.get("content", []) if block.get("type") == "text")
                    stop_reason = message.get("stopReason")
                    error = message.get("errorMessage")
                elif kind == "entry_appended":
                    entry = record.get("entry", {})
                    custom_type = entry.get("customType")
                    if custom_type == "executor_step_limit":
                        limited = True
                    elif custom_type == "executor_provider_request":
                        pending_request, raw_usage = True, None
                    elif custom_type == "executor_provider_usage":
                        raw_usage = entry["data"]["usage"]
                elif kind == "extension_error":
                    raise RuntimeError(f"Pi extension failed: {record.get('error')}")
                elif kind == "agent_settled":
                    settled = record
            if limited:
                status, answer = "step_limit", f"Stopped after {self.config.max_steps} model steps; task may be incomplete."
            elif settled.get("aborted"):
                status, answer = "interrupted", "Pi run was aborted."
            elif stop_reason != "stop":
                status, answer = "failed", error or f"Pi did not finish normally: {stop_reason}"
            else:
                status = "completed"
        except TimeoutError:
            status, answer = "timeout", f"Task exceeded {self.config.timeout:g} seconds."
            self._cancel()
        except KeyboardInterrupt:
            self._cancel()
            emit("run_finished", status="interrupted", steps=steps, usage=usage.as_dict())
            raise
        except Exception as exc:
            status, answer = "failed", str(exc)
            self.close()
        emit("run_finished", status=status, steps=steps, answer=answer, usage=usage.as_dict())
        return RunResult(status, answer, steps, trace.path if trace else None, usage)

    def _cancel(self):
        if self.rpc:
            try:
                self.rpc.request("abort", timeout=5)
            except (RuntimeError, TimeoutError, OSError):
                pass
        self.close()
