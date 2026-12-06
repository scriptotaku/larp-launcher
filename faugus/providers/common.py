"""Small parsing helpers shared by import providers."""

from __future__ import annotations

import json
from pathlib import Path


def load_json(path: Path, default):
    try:
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return default


def _yaml_scalar(value: str):
    value = value.strip()
    if not value:
        return {}
    if value in ("{}", "[]"):
        return {} if value == "{}" else []
    if value.casefold() in ("null", "none", "~"):
        return None
    if value.casefold() in ("true", "false"):
        return value.casefold() == "true"
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        return value[1:-1].replace("''", "'")
    try:
        return int(value)
    except ValueError:
        return value


def _minimal_yaml(text: str):
    """Parse the mapping subset used by Bottles and Lutris configuration."""

    root = {}
    stack = [(-1, root)]
    for raw_line in text.splitlines():
        if not raw_line.strip() or raw_line.lstrip().startswith(("#", "- ")):
            continue
        indent = len(raw_line) - len(raw_line.lstrip(" "))
        line = raw_line.strip()
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        key = key.strip().strip("'\"")
        while stack[-1][0] >= indent:
            stack.pop()
        parent = stack[-1][1]
        parsed = _yaml_scalar(value)
        parent[key] = parsed
        if isinstance(parsed, dict):
            stack.append((indent, parsed))
    return root


def load_yaml(path: Path):
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return {}

    try:
        import yaml
        parsed = yaml.safe_load(text)
        return parsed if isinstance(parsed, dict) else {}
    except (ImportError, ValueError, TypeError):
        return _minimal_yaml(text)


def first_nested_value(data, names):
    if not isinstance(data, dict):
        return None
    for name in names:
        value = data.get(name)
        if value not in (None, ""):
            return value
    for value in data.values():
        found = first_nested_value(value, names)
        if found not in (None, ""):
            return found
    return None
