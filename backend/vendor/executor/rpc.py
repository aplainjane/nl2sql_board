"""Pi's JSONL subprocess protocol. All model and tool execution stays in Pi."""

from collections import deque
import json
import os
from pathlib import Path
import queue
import signal
import subprocess
import threading
import time
from uuid import uuid4


class PiRPC:
    def __init__(self, command: list[str], *, cwd: Path, env: dict[str, str]):
        options = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {"start_new_session": True}
        self.process = subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, **options)
        self.records: queue.Queue = queue.Queue()
        self.stderr: deque[str] = deque(maxlen=30)
        self.threads = [threading.Thread(target=self._read_stdout, daemon=True),
                        threading.Thread(target=self._read_stderr, daemon=True)]
        for thread in self.threads:
            thread.start()

    def _read_stdout(self):
        try:
            # Binary readline splits only on LF, preserving U+2028/U+2029 inside JSON strings.
            for line in self.process.stdout:
                record = json.loads(line)
                if not isinstance(record, dict):
                    raise ValueError("Pi RPC record must be an object")
                self.records.put(record)
        except Exception as exc:
            self.records.put(exc)
        finally:
            self.records.put(None)

    def _read_stderr(self):
        for line in self.process.stderr:
            self.stderr.append(line.decode("utf-8", errors="replace").rstrip())

    def send(self, command: str, **fields) -> str:
        request_id = uuid4().hex
        if self.process.poll() is not None:
            raise RuntimeError(self.diagnostic("Pi process has exited"))
        self.process.stdin.write(json.dumps({"id": request_id, "type": command, **fields},
                                           ensure_ascii=False).encode("utf-8") + b"\n")
        self.process.stdin.flush()
        return request_id

    def receive(self, deadline: float) -> dict:
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("Timed out waiting for Pi")
            try:
                record = self.records.get(timeout=min(remaining, 0.2))
                break
            except queue.Empty:
                continue
        if record is None:
            raise RuntimeError(self.diagnostic("Pi closed its RPC stream"))
        if isinstance(record, Exception):
            raise RuntimeError(f"Invalid Pi RPC stream: {record}") from record
        return record

    def request(self, command: str, *, timeout: float = 30, **fields) -> dict:
        request_id = self.send(command, **fields)
        deadline = time.monotonic() + timeout
        while True:
            record = self.receive(deadline)
            if record.get("type") == "extension_error":
                raise RuntimeError(f"Pi extension failed: {record.get('error')}")
            if record.get("type") == "response" and record.get("id") == request_id:
                if not record.get("success"):
                    raise RuntimeError(record.get("error", f"Pi rejected {command}"))
                return record.get("data") or {}

    def diagnostic(self, message: str) -> str:
        return message + (": " + "\n".join(self.stderr) if self.stderr else "")

    def close(self):
        if self.process.poll() is None:
            try:
                self.process.stdin.close()
                self.process.wait(timeout=3)
            except (OSError, subprocess.TimeoutExpired):
                if os.name == "nt":
                    subprocess.run(["taskkill", "/PID", str(self.process.pid), "/T", "/F"],
                                   capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW, timeout=10)
                else:
                    try:
                        os.killpg(self.process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                if self.process.poll() is None:
                    self.process.kill()
                self.process.wait(timeout=5)
        for thread in self.threads:
            thread.join(timeout=2)
        for stream in (self.process.stdin, self.process.stdout, self.process.stderr):
            stream.close()
