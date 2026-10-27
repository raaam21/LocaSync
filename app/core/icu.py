"""Minimal ICU MessageFormat checker: brace balance, argument names/types,
`other` branch present, `select` keys unchanged.

ponytail: ignores apostrophe escaping ('{literal}'); add if source strings use it.
"""

import re

_COMPLEX = {"plural", "select", "selectordinal"}
_ICU_RE = re.compile(r"\{\s*\w+\s*,\s*(plural|select|selectordinal)\s*,")

Args = dict[str, tuple[str, frozenset[str]]]  # name -> (type, branch selectors)


class IcuError(ValueError):
    pass


def parse(msg: str) -> Args:
    args: Args = {}
    end = _message(msg, 0, args)
    if end != len(msg):
        raise IcuError(f"unmatched '}}' at {end}")
    return args


def _message(s: str, i: int, args: Args) -> int:
    """Consume text/arguments until an unmatched '}' or end; return that index."""
    while i < len(s) and s[i] != "}":
        i = _argument(s, i + 1, args) if s[i] == "{" else i + 1
    return i


def _until_brace(s: str, i: int) -> int:
    while i < len(s) and s[i] not in "{}":
        i += 1
    if i == len(s):
        raise IcuError("unclosed '{'")
    return i


def _argument(s: str, i: int, args: Args) -> int:
    j = _until_brace(s, i)
    name, _, rest = s[i:j].partition(",")
    name = name.strip()
    kind, _, pending = rest.partition(",")
    kind = kind.strip()
    if not name:
        raise IcuError("empty argument name")
    if kind not in _COMPLEX:
        if s[j] == "{":
            raise IcuError(f"unexpected '{{' in {{{name}}}")
        args[name] = (kind, frozenset())
        return j + 1

    selectors = []
    while s[j] == "{":
        words = pending.split()  # e.g. "offset:1 one" -> selector is the last word
        if not words:
            raise IcuError(f"branch without selector in {{{name}, {kind}}}")
        selectors.append(words[-1])
        k = _message(s, j + 1, args)
        if k == len(s):
            raise IcuError("unclosed '{'")
        start = k + 1
        j = _until_brace(s, start)
        pending = s[start:j]
    if pending.strip():
        raise IcuError(f"selector '{pending.strip()}' without branch in {{{name}, {kind}}}")
    if "other" not in selectors:
        raise IcuError(f"{{{name}, {kind}}} has no 'other' branch")
    args[name] = (kind, frozenset(selectors))
    return j + 1


def check(source: str, translation: str) -> list[str]:
    if not _ICU_RE.search(source):
        return []
    try:
        src = parse(source)
    except IcuError:
        return []  # broken source isn't the translator's fault; nothing to compare against
    try:
        dst = parse(translation)
    except IcuError as e:
        return [f"invalid ICU: {e}"]

    errors = [f"missing ICU argument `{n}`" for n in src if n not in dst]
    errors += [f"unexpected ICU argument `{n}`" for n in dst if n not in src]
    for name in src.keys() & dst.keys():
        (skind, ssel), (dkind, dsel) = src[name], dst[name]
        if skind != dkind:
            errors.append(f"`{name}` changed type {skind or 'simple'} -> {dkind or 'simple'}")
        elif skind == "select" and ssel != dsel:
            errors.append(f"`{name}` select keys changed: {sorted(ssel)} -> {sorted(dsel)}")
    return errors
