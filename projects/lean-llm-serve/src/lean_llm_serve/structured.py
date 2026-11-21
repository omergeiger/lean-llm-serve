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
