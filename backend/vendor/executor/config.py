"""Configuration for the Python host and its source-checkout Pi subprocess."""

from dataclasses import dataclass, field
import os
from pathlib import Path
import shutil
import subprocess
import math
import tomllib


THINKING_LEVELS = ("off", "minimal", "low", "medium", "high", "xhigh", "max")


@dataclass
class ExecutorConfig:
    workspace: Path
    model: str
    api_key: str = field(repr=False)
    base_url: str = "https://api.openai.com/v1"
    max_steps: int = 20
    timeout: float = 300
    allow_shell: bool = False
    trace_dir: Path | None = None
    pi_dir: Path = field(default_factory=lambda: Path(os.environ.get(
        "PI_SOURCE_DIR", str(Path(__file__).resolve().parents[2] / "external" / "pi"))))
    node_path: Path | None = None
    thinking: str = "off"
    debug: bool = False
    skill_dir: Path | None = None
    env_tools: Path | None = None  # tools the task environment provides (a folder with tools/tools.yaml), whatever the skill
    tool_context: dict = field(default_factory=dict)
    read_only: bool = False  # no write/edit built-ins: the agent acts only through its tools

    def __post_init__(self):
        self.workspace = self.workspace.resolve(strict=True)
        self.pi_dir = self.pi_dir.resolve()
        if self.node_path is not None:
            self.node_path = Path(self.node_path).expanduser().resolve()
        if not self.workspace.is_dir():
            raise ValueError("Workspace must be a directory")
        if not self.model.strip():
            raise ValueError("Set model.name in config.toml, --model, or OPENAI_MODEL")
        if not self.api_key.strip():
            raise ValueError("Set model.api_key in config.toml or OPENAI_API_KEY")
        if self.thinking not in THINKING_LEVELS:
            raise ValueError(f"model.thinking must be one of: {', '.join(THINKING_LEVELS)}")
        if type(self.debug) is not bool:
            raise ValueError("executor.debug must be true or false")
        if (type(self.max_steps) is not int or self.max_steps < 1
                or type(self.timeout) not in (int, float) or not math.isfinite(self.timeout) or self.timeout <= 0):
            raise ValueError("max_steps and timeout must be positive")

    def source_command(self, skill_tools: tuple[str, ...] = ()) -> list[str]:
        node = str(self.node_path) if self.node_path is not None else shutil.which("node")
        if not node:
            raise RuntimeError("Node.js was not found in this process's PATH. Set executor.node_path in "
                               "config.toml to your existing Node executable, or reopen the terminal after installing Node >=22.19")
        try:
            version = subprocess.check_output([node, "--version"], text=True, stderr=subprocess.PIPE).strip().lstrip("v")
        except OSError as exc:
            raise RuntimeError(f"Cannot start Node executable: {node}; check executor.node_path in config.toml") from exc
        if tuple(map(int, version.split("."))) < (22, 19, 0):
            raise RuntimeError(f"Node {version} is too old; upgrade system Node to >=22.19")
        package = self.pi_dir / "packages" / "coding-agent"
        resolver = package / "src" / "experimental" / "source-resolver.ts"
        entrypoint = package / "src" / "rpc-entry.ts"
        model_data = self.pi_dir / "packages" / "ai" / "src" / "providers" / "data" / "openai.json"
        if not all(path.exists() for path in (resolver, entrypoint, model_data, self.pi_dir / "node_modules")):
            raise RuntimeError("Pi source is not prepared. Run: python scripts/setup_pi.py")
        tools = ["read", "grep", "find", "ls"] if self.read_only else ["read", "write", "edit", "grep", "find", "ls"]
        # find needs fd and grep needs ripgrep on PATH: Pi cannot download them offline, so without them the tool
        # only ever fails (seen on Windows) - leave it out and the agent uses ls and read
        if not (shutil.which("fd") or shutil.which("fdfind")):
            tools.remove("find")
        if not shutil.which("rg"):
            tools.remove("grep")
        if self.allow_shell:
            tools.append("powershell" if os.name == "nt" else "bash")
        extensions = ["limits.ts", "usage.ts"] + (["skill_tools.ts"] if skill_tools else [])
        return [node, "--import", resolver.as_uri(), str(entrypoint),
                "--no-session", "--offline", "--no-approve", "--no-extensions",
                "--no-skills", "--no-prompt-templates", "--no-themes", "--no-context-files",
                "--no-mcp", *(arg for name in extensions
                              for arg in ("--extension", str(Path(__file__).with_name(name)))),
                "--provider", "executor", "--model", self.model, "--thinking", self.thinking,
                "--tools", ",".join(tools + list(skill_tools))]

    def model_config(self) -> dict:
        return {"providers": {"executor": {
            "api": "openai-completions", "baseUrl": self.base_url,
            "apiKey": "$OPENAI_API_KEY", "authHeader": True,
            "models": [{"id": self.model, "reasoning": self.thinking != "off",
                        "thinkingLevelMap": {self.thinking: self.thinking} if self.thinking != "off" else {},
                        "compat": {"supportsStore": False, "supportsDeveloperRole": False,
                                   "supportsReasoningEffort": self.thinking != "off", "maxTokensField": "max_tokens"}}],
        }}}


def load_config(path: Path | None = None, *, overrides: dict | None = None,
                environ: dict | None = None, cwd: Path | None = None) -> ExecutorConfig:
    """Merge CLI > environment > TOML > defaults. File paths are relative to the TOML file."""
    cwd = (cwd or Path.cwd()).resolve()
    environment = os.environ if environ is None else environ
    config_path = (cwd / (path or "config.toml")).resolve()
    values = {"workspace": cwd, "model": "", "api_key": ""}
    sections = {
        "model": {"name": "model", "api_key": "api_key", "base_url": "base_url", "thinking": "thinking"},
        "executor": {key: key for key in ("workspace", "max_steps", "timeout", "allow_shell", "trace_dir", "pi_dir", "node_path", "debug")},
    }
    path_fields = {"workspace", "trace_dir", "pi_dir", "node_path"}
    if path is not None or config_path.exists():
        try:
            data = tomllib.loads(config_path.read_text(encoding="utf-8-sig"))
        except OSError as exc:
            raise ValueError(f"Cannot read config file: {config_path}") from exc
        except tomllib.TOMLDecodeError as exc:
            raise ValueError(f"Invalid TOML config: {config_path}: {exc}") from exc
        unknown = data.keys() - sections.keys()
        if unknown:
            raise ValueError(f"Unknown config section: {', '.join(sorted(unknown))}")
        for section, fields in sections.items():
            table = data.get(section, {})
            if not isinstance(table, dict):
                raise ValueError(f"Config [{section}] must be a table")
            unknown = table.keys() - fields.keys()
            if unknown:
                raise ValueError(f"Unknown config field in [{section}]: {', '.join(sorted(unknown))}")
            for name, value in table.items():
                key = fields[name]
                if key in ("allow_shell", "debug"):
                    valid = type(value) is bool
                elif key == "max_steps":
                    valid = type(value) is int and value > 0
                elif key == "timeout":
                    valid = type(value) in (int, float) and math.isfinite(value) and value > 0
                else:
                    valid = isinstance(value, str)
                if not valid:
                    raise ValueError(f"Invalid value type or range for {section}.{name}")
                if key in path_fields:
                    if not value.strip():
                        raise ValueError(f"{section}.{name} must not be empty")
                    value = (config_path.parent / Path(value).expanduser()).resolve()
                values[key] = value
    for variable, key in {"OPENAI_MODEL": "model", "OPENAI_API_KEY": "api_key",
                          "OPENAI_BASE_URL": "base_url", "PI_SOURCE_DIR": "pi_dir"}.items():
        if environment.get(variable):
            value = environment[variable]
            values[key] = (cwd / Path(value).expanduser()).resolve() if key in path_fields else value
    for key, value in (overrides or {}).items():
        if value is not None:
            values[key] = (cwd / Path(value).expanduser()).resolve() if key in path_fields else value
    return ExecutorConfig(**values)
