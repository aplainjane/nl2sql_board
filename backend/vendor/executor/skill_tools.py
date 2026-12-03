"""Skill-bundled tools: load ``tools/tools.yaml`` from a skill package and run one call.

A skill without ``tools/tools.yaml`` has no tools. Each declared tool is a Python
function ``fn(args: dict, context: dict)`` returning a string or JSON-serializable
data. ``skill_tools.ts`` registers the tools in Pi and runs this file as a
subprocess for every call: argv = <file> <function>, stdin = {"args", "context"},
stdout = one JSON reply {"ok", "content" | "error"}.
"""

from dataclasses import dataclass
import importlib.util
import json
import time
from pathlib import Path
import re
import sys

MANIFEST = Path("tools") / "tools.yaml"
NAME = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
RESERVED = {"read", "write", "edit", "grep", "find", "ls", "bash", "powershell"}
FIELDS = {"name", "description", "entry", "parameters", "timeout"}
# System tools (src/kernel/tools.yaml): a skill lists them as `- kernel: <name>`.
KERNEL_MANIFEST = Path(__file__).resolve().parents[1] / "kernel" / "tools.yaml"


def kernel_tools() -> dict[str, dict]:
    import yaml
    if not KERNEL_MANIFEST.is_file():
        return {}
    data = yaml.safe_load(KERNEL_MANIFEST.read_text(encoding="utf-8")) or {}
    return {t["name"]: t for t in data.get("tools") or []}


@dataclass(frozen=True)
class SkillTool:
    name: str
    description: str
    parameters: dict
    file: Path
    function: str
    timeout: float = 30

    def spec(self) -> dict:
        return {"name": self.name, "description": self.description,
                "parameters": self.parameters, "file": str(self.file),
                "function": self.function, "timeout": self.timeout}


def load_tools(skill_dir: Path) -> tuple[SkillTool, ...]:
    """Validate and return the skill's tools (its own and the system tools it lists);
    () when it has no tools/tools.yaml."""
    import yaml

    root = Path(skill_dir).resolve()
    manifest = root / MANIFEST
    if not manifest.is_file():
        return ()
    try:
        data = yaml.safe_load(manifest.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ValueError(f"invalid {MANIFEST}: {exc}") from exc
    entries = data.get("tools") if isinstance(data, dict) else None
    if not isinstance(entries, list) or not entries:
        raise ValueError(f"{MANIFEST} must define a non-empty 'tools' list")
    tools_dir = manifest.parent
    tools, seen = [], set()
    system = None
    for i, entry in enumerate(entries):
        where = f"{MANIFEST} tools[{i}]"
        if not isinstance(entry, dict):
            raise ValueError(f"{where} must be a mapping")
        if "kernel" in entry:
            system = kernel_tools() if system is None else system
            spec = system.get(entry["kernel"])
            if spec is None or entry.keys() - {"kernel"}:
                raise ValueError(f"{where}: unknown system tool {entry.get('kernel')!r} "
                                 f"(available: {', '.join(system)})")
            if spec["name"] in seen:
                raise ValueError(f"{where} name is duplicated: {spec['name']}")
            seen.add(spec["name"])
            file_name, _, function = spec["entry"].partition(":")
            params = spec.get("parameters") or {}
            tools.append(SkillTool(spec["name"], " ".join(spec["description"].split()),
                                   {**params, "type": "object", "properties": params.get("properties") or {}},
                                   (KERNEL_MANIFEST.parent / file_name).resolve(), function,
                                   float(spec.get("timeout", 600))))
            continue
        if entry.keys() - FIELDS:
            raise ValueError(f"{where} has unknown fields: {sorted(entry.keys() - FIELDS)}")
        name = entry.get("name")
        if not isinstance(name, str) or not NAME.match(name):
            raise ValueError(f"{where} name must match {NAME.pattern}")
        if name in RESERVED or name in seen:
            raise ValueError(f"{where} name is reserved or duplicated: {name}")
        seen.add(name)
        description = entry.get("description")
        if not isinstance(description, str) or not description.strip():
            raise ValueError(f"{where} needs a description")
        parameters = entry.get("parameters") or {}
        if not isinstance(parameters, dict) or parameters.get("type", "object") != "object":
            raise ValueError(f"{where} parameters must be a JSON Schema object")
        parameters = {**parameters, "type": "object",
                      "properties": parameters.get("properties") or {}}
        target = entry.get("entry")
        file_name, _, function = target.partition(":") if isinstance(target, str) else ("", "", "")
        file = tools_dir / file_name
        if not function.isidentifier() or file.suffix != ".py" or file.is_symlink() \
                or not file.resolve().is_relative_to(tools_dir) or not file.is_file():
            raise ValueError(f"{where} entry must be '<file>.py:<function>' inside tools/")
        try:
            compile(file.read_text(encoding="utf-8"), str(file), "exec")
        except SyntaxError as exc:
            raise ValueError(f"{where} entry does not compile: {exc}") from exc
        timeout = entry.get("timeout", 30)
        if type(timeout) not in (int, float) or not 0 < timeout <= 43200:
            raise ValueError(f"{where} timeout must be in (0, 43200] seconds")
        tools.append(SkillTool(name, description.strip(), parameters, file.resolve(),
                               function, float(timeout)))
    return tuple(tools)


def _clip(value, depth: int = 0):
    """A bounded copy of a tool's args/result for the job's call log."""
    if isinstance(value, str):
        return value if len(value) <= 4000 else value[:4000] + f"… ({len(value)} chars)"
    if depth >= 6:
        return "…"
    if isinstance(value, dict):
        return {str(k): _clip(v, depth + 1) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        items = [_clip(v, depth + 1) for v in value[:100]]
        return items + [f"… ({len(value)} items)"] if len(value) > 100 else items
    return value if value is None or isinstance(value, (bool, int, float)) else str(value)


def _log_call(context: dict, tool: str, args, started: float, reply: dict, result=None) -> None:
    """Inside a job, every tool call (system or the skill's own) is kept with its result in calls.jsonl."""
    job_dir = context.get("job_dir") if isinstance(context, dict) else None
    if not job_dir:
        return
    record = {"tool": tool, "start": started, "end": time.time(), "ok": reply["ok"], "args": _clip(args)}
    if reply["ok"]:
        record["result"] = _clip(result)
    else:
        record["error"] = reply["error"]
    try:
        with (Path(job_dir) / "calls.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
    except OSError:
        pass


def main() -> None:
    file, function = Path(sys.argv[1]), sys.argv[2]
    tool = sys.argv[3] if len(sys.argv) > 3 else function
    started, request, result = time.time(), {}, None
    reply_to = sys.stdout
    sys.stdout = sys.stderr  # prints inside a tool must not corrupt the reply
    try:
        request = json.loads(sys.stdin.read() or "{}")
        sys.path.insert(0, str(file.parent))
        kernel_path = (request.get("context") or {}).get("kernel_path")
        if kernel_path:  # a skill's own tools reach the kernel with `from kernel.client import Kernel`
            sys.path.insert(0, kernel_path)
        spec = importlib.util.spec_from_file_location(f"skill_tool_{file.stem}", file)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        result = getattr(module, function)(request.get("args") or {}, request.get("context") or {})
        text = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False, default=str)
        reply = {"ok": True, "content": text}
    except Exception as exc:
        reply = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    _log_call(request.get("context") or {} if isinstance(request, dict) else {}, tool,
              request.get("args") if isinstance(request, dict) else None, started, reply, result)
    reply_to.write(json.dumps(reply, ensure_ascii=False))
    reply_to.flush()


if __name__ == "__main__":
    main()
