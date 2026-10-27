"""Nested JSON <-> flat {dotted.path: text}.

Path segments are joined with '.'; list indices are written as '[i]'.
Literal '.', '\\' and a leading '[' inside keys are backslash-escaped so every
path round-trips.
"""

from typing import Any


def _escape(key: str) -> str:
    key = key.replace("\\", "\\\\").replace(".", "\\.")
    return "\\" + key if key.startswith("[") else key


def _split(path: str) -> list[str]:
    parts, cur, i = [], [], 0
    while i < len(path):
        c = path[i]
        if c == "\\" and i + 1 < len(path):
            cur.append("\\" + path[i + 1])  # keep escape marker until we know the segment
            i += 2
            continue
        if c == ".":
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(c)
        i += 1
    parts.append("".join(cur))
    return parts


def _segment(raw: str) -> str | int:
    if raw.startswith("[") and raw.endswith("]") and raw[1:-1].isdigit():
        return int(raw[1:-1])
    out, i = [], 0
    while i < len(raw):
        if raw[i] == "\\" and i + 1 < len(raw):
            i += 1
        out.append(raw[i])
        i += 1
    return "".join(out)


def flatten(data: dict[str, Any]) -> dict[str, str]:
    out: dict[str, str] = {}

    def walk(node: Any, prefix: str) -> None:
        if isinstance(node, dict):
            items = ((_escape(k), v) for k, v in node.items())
        elif isinstance(node, list):
            items = ((f"[{i}]", v) for i, v in enumerate(node))
        elif isinstance(node, str):
            out[prefix] = node
            return
        else:
            raise ValueError(f"{prefix or '<root>'}: expected string, got {type(node).__name__}")
        for seg, child in items:
            walk(child, f"{prefix}.{seg}" if prefix else seg)

    if not isinstance(data, dict):
        raise ValueError("top level must be a JSON object")
    walk(data, "")
    return out


def unflatten(flat: dict[str, str]) -> dict[str, Any]:
    root: dict = {}
    for path, text in flat.items():
        segs = [_segment(s) for s in _split(path)]
        node = root
        for seg in segs[:-1]:
            node = node.setdefault(seg, {})
        node[segs[-1]] = text
    return _lists(root)


def _lists(node: Any) -> Any:
    """Turn dicts keyed only by ints (list indices) back into lists."""
    if not isinstance(node, dict):
        return node
    node = {k: _lists(v) for k, v in node.items()}
    if node and all(isinstance(k, int) for k in node):
        return [node[k] for k in sorted(node)]
    return node
