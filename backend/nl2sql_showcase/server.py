"""HTTP server (standard library only): static frontend, JSON API, and one SSE stream per run.

    GET /api/meta            -> Meta
    GET /api/questions       -> QuestionList (no gold SQL)
    GET /api/run?question_id=minidev-195
    GET /api/run?db_id=financial&question=...&evidence=...
                             -> text/event-stream of RunEvent (event name = type, data = JSON)
"""

import json
import mimetypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import queue
import threading
from urllib.parse import parse_qs, urlparse

from . import contract
from .bird import Bird
from .config import ROOT, Settings, live_problem
from .pipeline import Run, RunRequest

STATIC = {"/fixtures/": ROOT / "fixtures", "/contract/": ROOT / "contract"}
FRONTEND = ROOT / "frontend"


class App:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.bird = Bird(settings)
        self.slots = threading.BoundedSemaphore(settings.max_runs)

    def meta(self) -> dict:
        problem = live_problem(self.settings)
        return contract.check({
            "live": problem is None and self.bird.problem is None,
            "live_reason": problem or self.bird.problem,
            "model": self.settings.model or None,
            "data": self.bird.problem is None,
            "data_reason": self.bird.problem,
        }, "Meta")

    def questions(self) -> dict:
        if self.bird.problem:
            return {"questions": [], "databases": []}
        return contract.check({"questions": self.bird.questions(), "databases": self.bird.databases()},
                              "QuestionList")

    def request_for(self, params: dict) -> RunRequest:
        qid = params.get("question_id")
        if qid:
            item = self.bird.items.get(qid)
            if item is None:
                raise ValueError(f"没有这道题：{qid}")
            task = {"source": "bird", "question_id": qid, "db_id": item["db_id"], "question": item["question"],
                    "evidence": item.get("evidence") or "", "difficulty": item.get("difficulty")}
            return RunRequest(task, self.bird.db_path(item["db_id"]), item.get("SQL"))
        question = (params.get("question") or "").strip()
        db_id = params.get("db_id") or ""
        if not question or not db_id:
            raise ValueError("需要 question_id，或者 db_id 加 question")
        task = {"source": "custom", "question_id": None, "db_id": db_id, "question": question[:2000],
                "evidence": (params.get("evidence") or "").strip()[:2000], "difficulty": None}
        return RunRequest(task, self.bird.db_path(db_id), None)


def make_handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):  # keep the console quiet apart from runs
            pass

        def _json(self, data, status=200):
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _file(self, path: Path):
            if not path.is_file():
                return self._json({"error": "not found"}, 404)
            body = path.read_bytes()
            kind = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            if path.suffix in (".jsonl", ".ts"):
                kind = "text/plain"
            if kind.startswith("text/") or kind in ("application/javascript", "application/json"):
                kind += "; charset=utf-8"
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            url = urlparse(self.path)
            params = {k: v[0] for k, v in parse_qs(url.query).items()}
            path = url.path
            try:
                if path == "/api/meta":
                    return self._json(app.meta())
                if path == "/api/questions":
                    return self._json(app.questions())
                if path == "/api/run":
                    return self._run(params)
            except ValueError as exc:
                return self._json({"error": str(exc)}, 400)
            for prefix, folder in STATIC.items():
                if path.startswith(prefix):
                    return self._file(_inside(folder, path[len(prefix):]))
            return self._file(_inside(FRONTEND, path.lstrip("/") or "index.html"))

        def _run(self, params):
            if app.meta()["live"] is False:
                return self._json({"error": app.meta()["live_reason"]}, 503)
            request = app.request_for(params)
            if not app.slots.acquire(blocking=False):
                return self._json({"error": "同时在跑的演示太多了，请稍后再试"}, 429)
            events: queue.Queue = queue.Queue()
            run = Run(app.settings, request, events.put)
            worker = threading.Thread(target=self._work, args=(run, events), daemon=True)
            try:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Accel-Buffering", "no")
                self.send_header("Connection", "close")
                self.end_headers()
                self.close_connection = True
                worker.start()
                while True:
                    try:
                        event = events.get(timeout=15)
                    except queue.Empty:
                        self.wfile.write(b": keep-alive\n\n")
                        self.wfile.flush()
                        continue
                    if event is None:
                        break
                    data = json.dumps(event, ensure_ascii=False, default=str)
                    self.wfile.write(f"event: {event['type']}\ndata: {data}\n\n".encode("utf-8"))
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, OSError):
                run.cancel()  # the page was closed or the run was stopped from the page
            finally:
                if not worker.is_alive():
                    app.slots.release()
                else:
                    threading.Thread(target=lambda: (worker.join(), app.slots.release()), daemon=True).start()

        @staticmethod
        def _work(run: Run, events: queue.Queue):
            try:
                run.run()
            except Exception as exc:  # last resort: still close the stream
                print(f"[run {run.run_id}] {type(exc).__name__}: {exc}", flush=True)
            finally:
                events.put(None)

    return Handler


def _inside(folder: Path, rel: str) -> Path:
    path = (folder / rel).resolve()
    return path if path.is_relative_to(folder.resolve()) else folder / "__missing__"


def serve(settings: Settings):
    app = App(settings)
    meta = app.meta()
    print(f"NL2SQL 过程展示: http://{settings.host}:{settings.port}/", flush=True)
    print(f"  数据: {'可用，' + str(len(app.bird.items)) + ' 道题' if meta['data'] else meta['data_reason']}", flush=True)
    print(f"  模型: {'可以真跑，' + settings.model if meta['live'] else '只能看示例数据（' + str(meta['live_reason']) + '）'}",
          flush=True)
    server = ThreadingHTTPServer((settings.host, settings.port), make_handler(app))
    server.daemon_threads = True
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
