"""Structured output (FR-3): the final text must parse and validate against the request schema.

Failure raises `structured_output_failed`; a success never carries invalid JSON. The error
names nothing from the output (P1 content is never written to errors or logs).

ReDoS (threat-model section 7 open item): a caller-supplied `pattern` or `patternProperties` is a
regex that Python `re` would run on model output on the event loop. Decision: refuse both, at
request validation, with `unsupported_feature` (`reject_regex_keywords`). `re` has no timeout and
a small bound (length cap) does not stop catastrophic backtracking, so refusing is the only
cheap, complete fix. Callers constrain strings with `enum`, `minLength`/`maxLength` or `format`
(annotation only). llama.cpp also gets the schema as a grammar, so it never needed `pattern`.
"""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import unquote

from jsonschema.validators import validator_for

from .errors import ApiError

# Keywords whose value is data (not a subschema) and keywords whose value maps names to subschemas.
_DATA_KEYS = frozenset({"enum", "const", "default", "examples", "required"})
_NAME_MAPS = frozenset({"properties", "$defs", "definitions", "dependentSchemas", "dependencies"})
_MAX_DEPTH = 64


_REF_KEYS = frozenset({"$ref", "$dynamicRef", "$recursiveRef"})


def _mentions_ref(schema: Any) -> bool:
    """True if any `$ref`-family key appears anywhere (iterative: no recursion limit to trip)."""
    stack = [schema]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            if not _REF_KEYS.isdisjoint(node):
                return True
            stack.extend(node.values())
        elif isinstance(node, list):
            stack.extend(node)
    return False


MAX_REFS = 8  # AD-60: `$ref` occurrences allowed per schema


def _refuse(message: str) -> ApiError:
    return ApiError("unsupported_feature", message, param="response_format")


def _resolve_pointer(root: Any, ref: str) -> Any:
    """Follow a local `#/a/b` JSON pointer; None if it does not resolve."""
    node = root
    for part in ref[2:].split("/") if ref != "#" else []:
        part = unquote(part).replace("~1", "/").replace("~0", "~")
        if isinstance(node, dict) and part in node:
            node = node[part]
        elif isinstance(node, list) and part.isdigit() and int(part) < len(node):
            node = node[int(part)]
        else:
            return None
    return node


def _refs_in(node: Any) -> list[str]:
    """Every `$ref` string under `node` (iterative), refusing the dynamic variants."""
    found: list[str] = []
    stack = [node]
    while stack:
        cur = stack.pop()
        if isinstance(cur, dict):
            if "$dynamicRef" in cur or "$recursiveRef" in cur:
                raise _refuse("response_format schema keywords '$dynamicRef' and '$recursiveRef' are not supported")
            if isinstance(cur.get("$ref"), str):
                found.append(cur["$ref"])
            stack.extend(cur.values())
        elif isinstance(cur, list):
            stack.extend(cur)
    return found


def reject_ref_hazards(schema: Any) -> None:
    """Raise `unsupported_feature` for `$dynamicRef`/`$recursiveRef`, more than MAX_REFS `$ref`, or a cyclic `$ref`.

    Recursive schemas are therefore unsupported (AD-60): validation cost on the event loop stays bounded.
    Local refs must be JSON pointers (`#/...`); a `#name` anchor ref is refused because it cannot be
    checked for cycles here. Remote refs are never fetched and fail validation later.
    """
    refs = _refs_in(schema)
    if len(refs) > MAX_REFS:
        raise _refuse(f"response_format schema may contain at most {MAX_REFS} $ref")
    done: set[int] = set()

    def visit(node: Any, path: tuple[int, ...]) -> None:
        for ref in _refs_in(node):
            if not ref.startswith("#"):
                continue
            if ref != "#" and not ref.startswith("#/"):
                raise _refuse("response_format schema $ref must be a JSON pointer such as '#/$defs/name'")
            target = _resolve_pointer(schema, ref)
            if target is None:
                continue
            if id(target) in path:
                raise _refuse("response_format schema may not contain a recursive $ref")
            if id(target) not in done:
                visit(target, (*path, id(target)))
                done.add(id(target))

    visit(schema, (id(schema),))


def reject_regex_keywords(schema: Any, _depth: int = 0, _strict: bool | None = None) -> None:
    """Raise `unsupported_feature` if `pattern` or `patternProperties` appears as a keyword anywhere.

    A property *named* "pattern" (a key under `properties`) is data and stays allowed. Values of
    `enum`/`const`/`default`/`examples` are skipped only while the schema has no `$ref`: a `$ref`
    can point a JSON pointer into such data (`#/const`) and have it evaluated as a subschema, which
    would smuggle a `pattern` past the scan (cycle 11 finding, a 16 s event-loop stall). With any
    `$ref` present the scan is strict and looks inside data too.
    """
    if _strict is None:
        _strict = _mentions_ref(schema)
    if _depth > _MAX_DEPTH:
        raise ApiError("unsupported_feature", "response_format schema is nested too deeply", param="response_format")
    if isinstance(schema, list):
        for item in schema:
            reject_regex_keywords(item, _depth + 1, _strict)
        return
    if not isinstance(schema, dict):
        return
    for key, value in schema.items():
        if key in ("pattern", "patternProperties"):
            raise ApiError(
                "unsupported_feature",
                f"response_format schema keyword {key!r} is not supported; use enum, minLength or maxLength",
                param="response_format",
            )
        if key in _DATA_KEYS and not _strict:
            continue
        if key in _NAME_MAPS and isinstance(value, dict):
            for sub in value.values():
                reject_regex_keywords(sub, _depth + 1, _strict)
        else:
            reject_regex_keywords(value, _depth + 1, _strict)


MAX_OUTPUT_DEPTH = 16  # R17: nesting of model output accepted for validation (AD-60)


def _too_deep(text: str, limit: int = MAX_OUTPUT_DEPTH) -> bool:
    """True if brackets nest deeper than `limit` outside strings. Iterative, no recursion limit to trip."""
    depth, in_str, esc = 0, False, False
    for ch in text:
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
        elif ch in "[{":
            depth += 1
            if depth > limit:
                return True
        elif ch in "]}":
            depth -= 1
    return False


def validate_output(text: str, schema: dict[str, Any]) -> None:
    # Before json.loads and the schema walk (R17): deep output made json.loads raise RecursionError (a 500) and
    # multiplies the cost of recursive or duplicated schema branches on the event loop.
    if _too_deep(text):
        raise ApiError("structured_output_failed", "model output was nested too deeply")
    try:
        value = json.loads(text)
    except ValueError:
        raise ApiError("structured_output_failed", "model output was not valid JSON") from None
    validator = validator_for(schema)(schema)  # remote $ref lookups are not performed
    try:
        valid = validator.is_valid(value)
    except Exception:  # unresolvable $ref and similar: treat as failure, not a 500
        valid = False
    if not valid:
        raise ApiError("structured_output_failed", "model output did not match the response_format schema")
