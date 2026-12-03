"""The interface contract: contract/nl2sql.schema.json is the single source.

The server has only the standard library (plus PyYAML for the executor), so this module carries a small
validator for the subset of JSON Schema the contract uses: type, enum, const, properties, required,
additionalProperties: false, items, $ref, oneOf. Every event and response is checked before it is sent.
"""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCHEMA_PATH = ROOT / "contract" / "nl2sql.schema.json"
SCHEMA = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
DEFS = SCHEMA["$defs"]

_TYPES = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "boolean": lambda v: isinstance(v, bool),
    "null": lambda v: v is None,
}


class ContractError(ValueError):
    pass


def _errors(value, schema: dict, path: str) -> list[str]:
    if "$ref" in schema:
        name = schema["$ref"].rsplit("/", 1)[-1]
        return _errors(value, DEFS[name], path)
    if "oneOf" in schema:
        results = [_errors(value, option, path) for option in schema["oneOf"]]
        matched = sum(1 for r in results if not r)
        if matched == 1:
            return []
        if matched > 1:
            return [f"{path}: matches more than one option"]
        # prefer the option whose discriminators (const fields such as type/stage) matched
        best = min(results, key=lambda r: (any("expected '" in e or 'expected "' in e for e in r), len(r)))
        return best if len(best) <= 3 else [f"{path}: matches none of the options; e.g. {best[0]}"]
    out = []
    if "const" in schema and value != schema["const"]:
        return [f"{path}: expected {schema['const']!r}, got {value!r}"]
    if "enum" in schema and value not in schema["enum"]:
        return [f"{path}: {value!r} not in {schema['enum']}"]
    if "type" in schema:
        types = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if not any(_TYPES[t](value) for t in types):
            return [f"{path}: expected {'/'.join(types)}, got {type(value).__name__}"]
    if isinstance(value, dict) and "properties" in schema:
        props = schema["properties"]
        for key in schema.get("required", []):
            if key not in value:
                out.append(f"{path}.{key}: missing")
        if schema.get("additionalProperties") is False:
            for key in value.keys() - props.keys():
                out.append(f"{path}.{key}: not in contract")
        for key, sub in props.items():
            if key in value:
                out += _errors(value[key], sub, f"{path}.{key}")
    if isinstance(value, list) and "items" in schema:
        for i, item in enumerate(value):
            out += _errors(item, schema["items"], f"{path}[{i}]")
    return out


def errors(value, definition: str) -> list[str]:
    return _errors(value, DEFS[definition], definition)


def check(value, definition: str):
    """Return value unchanged, or raise ContractError listing what does not match."""
    problems = errors(value, definition)
    if problems:
        raise ContractError("; ".join(problems[:8]))
    return value
