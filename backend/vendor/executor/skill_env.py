"""How a skill's own tool reaches the task environment: by calling the environment's tools by name.

A skill tool may not open files (kernel.toolcheck), yet a tool that profiles a column or checks a query needs
the task's database. The environment's tools (e.g. BIRD's db_query) are trusted code the platform gives every
run; ``call_env`` runs one of them with the run's context and returns what it returns. Usage in a skill tool::

    from skill_env import call_env

    def profile_column(args, context):
        out = call_env(context, "db_query", {"sql": f"SELECT {args['column']}, COUNT(*) FROM ...", "limit": 50})
"""

import importlib.util
from pathlib import Path


class EnvError(RuntimeError):
    """The environment tool is unknown or failed."""


def env_tool_names(context: dict) -> list[str]:
    return [t.get("name") for t in (context or {}).get("env_tools") or []]


def call_env(context: dict, name: str, args: dict | None = None):
    """Run the environment tool ``name`` with ``args`` and the run's context; its result as it returns it."""
    spec = next((t for t in (context or {}).get("env_tools") or [] if t.get("name") == name), None)
    if spec is None:
        raise EnvError(f"no environment tool {name!r} (available: {', '.join(env_tool_names(context)) or 'none'})")
    file = Path(spec["file"])
    loader = importlib.util.spec_from_file_location(f"env_tool_{file.stem}", file)
    module = importlib.util.module_from_spec(loader)
    loader.loader.exec_module(module)
    try:
        return getattr(module, spec["function"])(dict(args or {}), context)
    except Exception as exc:  # the caller sees why, as a tool error
        raise EnvError(f"{name}: {type(exc).__name__}: {exc}") from exc
