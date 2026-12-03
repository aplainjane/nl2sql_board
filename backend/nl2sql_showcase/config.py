"""Settings from this project's own config.toml (git-ignored). The key is never logged or returned."""

from dataclasses import dataclass, field
import os
from pathlib import Path
import tomllib

ROOT = Path(__file__).resolve().parents[2]


@dataclass
class Settings:
    model: str = ""
    api_key: str = field(default="", repr=False)
    base_url: str = "https://api.openai.com/v1"
    thinking: str = "off"
    pi_dir: Path | None = None
    node_path: Path | None = None
    max_steps: int = 30
    stage_timeout: float = 300
    split_dir: Path | None = None
    databases: Path | None = None
    host: str = "127.0.0.1"
    port: int = 8766
    work_dir: Path = ROOT / "runs"
    max_runs: int = 2


def _path(value, base: Path) -> Path | None:
    if not value:
        return None
    p = Path(str(value)).expanduser()
    return p if p.is_absolute() else (base / p).resolve()


def load(path: Path | None = None) -> Settings:
    path = Path(path) if path else ROOT / "config.toml"
    data = tomllib.loads(path.read_text(encoding="utf-8-sig")) if path.is_file() else {}
    base = path.parent
    model, executor = data.get("model", {}), data.get("executor", {})
    bird, server = data.get("data", {}), data.get("server", {})
    env = os.environ
    s = Settings()
    s.model = env.get("OPENAI_MODEL") or model.get("name", "")
    s.api_key = env.get("OPENAI_API_KEY") or model.get("api_key", "")
    s.base_url = env.get("OPENAI_BASE_URL") or model.get("base_url", s.base_url)
    s.thinking = model.get("thinking", s.thinking)
    s.pi_dir = _path(env.get("PI_SOURCE_DIR") or executor.get("pi_dir"), base)
    s.node_path = _path(executor.get("node_path"), base)
    s.max_steps = int(executor.get("max_steps", s.max_steps))
    s.stage_timeout = float(executor.get("stage_timeout", s.stage_timeout))
    s.split_dir = _path(bird.get("split_dir"), base)
    s.databases = _path(bird.get("databases"), base)
    s.host = server.get("host", s.host)
    s.port = int(server.get("port", s.port))
    s.work_dir = _path(server.get("work_dir"), base) or s.work_dir
    s.max_runs = int(server.get("max_runs", s.max_runs))
    return s


def live_problem(s: Settings) -> str | None:
    """Why a real model run is impossible, in words for the page; None when it can run."""
    if not s.model.strip():
        return "config.toml 里没有填 model.name"
    if not s.api_key.strip():
        return "config.toml 里没有填 model.api_key"
    if s.pi_dir is None:
        return "config.toml 里没有填 executor.pi_dir（Pi 源码目录）"
    if not (s.pi_dir / "packages" / "coding-agent" / "src" / "rpc-entry.ts").is_file() \
            or not (s.pi_dir / "node_modules").is_dir():
        return f"Pi 源码目录不完整：{s.pi_dir}"
    return None
