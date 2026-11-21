"""Chat-completions request validation (step 1 subset; the rest lands in step 3).

M2 fields (tools, tool_choice, role tool, ...) pass through one feature gate and are
refused with `unsupported_feature` (FR-33). Flipping that gate is the M2 seam.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from jsonschema.exceptions import SchemaError
from jsonschema.validators import validator_for

from .auth import Tier
from .engine.base import ChatRequest
from .errors import ApiError
from .structured import reject_ref_hazards, reject_regex_keywords

# M2 feature gate: set to True only when tool calls are implemented.
TOOLS_ENABLED = False
_M2_FIELDS = ("tools", "tool_choice", "parallel_tool_calls", "functions", "function_call")
_M2_MESSAGE_FIELDS = ("tool_calls", "tool_call_id", "function_call")
_ROLES = ("system", "user", "assistant")
_ID_RE = re.compile(r"[A-Za-z0-9_-]{1,64}")  # FR-33 charset for session_id and user


@dataclass(frozen=True)
class ParsedChat:
    request: ChatRequest
    stream: bool
    include_usage: bool
    session_id: str | None


def _bad(message: str, param: str | None = None) -> ApiError:
    return ApiError("invalid_request", message, param=param)


def _opt_number(body: dict, name: str, lo: float, hi: float) -> float | None:
    v = body.get(name)
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
        raise _bad(f"{name} must be a number in [{lo:g}, {hi:g}]", name)
    return float(v)


def _parse_response_format(rf: Any) -> dict[str, Any] | None:
    """Return the JSON schema for `json_schema`, None for text; refuse anything else (FR-3)."""
    if rf is None:
        return None
    if not isinstance(rf, dict):
        raise _bad("response_format must be an object", "response_format")
    kind = rf.get("type")
    if kind == "text":
        return None
    if kind != "json_schema":
        raise ApiError("unsupported_feature", "response_format type must be text or json_schema", param="response_format")
    spec = rf.get("json_schema")
    schema = spec.get("schema") if isinstance(spec, dict) else None
    if not isinstance(schema, dict):
        raise _bad("response_format.json_schema.schema must be an object", "response_format")
    reject_regex_keywords(schema)  # before check_schema: never compile a caller-supplied regex
    reject_ref_hazards(schema)  # AD-60: no recursive schemas, at most 8 $ref
    try:
        validator_for(schema).check_schema(schema)
    except SchemaError:
        raise _bad("response_format.json_schema.schema is not a valid JSON Schema", "response_format") from None
    return schema


def parse_chat_request(body: Any, *, model_name: str, tier: Tier, output_caps: dict[Tier, int]) -> ParsedChat:
    if not isinstance(body, dict):
        raise _bad("request body must be a JSON object")

    if not TOOLS_ENABLED:
        for f in _M2_FIELDS:
            if body.get(f) is not None:
                raise ApiError("unsupported_feature", f"{f} is not supported", param=f)

    model = body.get("model")
    if model is not None and model != model_name:
        raise _bad(f"unknown model; use {model_name!r}", "model")

    messages = body.get("messages")
    if not isinstance(messages, list) or not messages:
        raise _bad("messages must be a non-empty list", "messages")
    clean: list[dict[str, Any]] = []
    for i, m in enumerate(messages):
        if not isinstance(m, dict):
            raise _bad("each message must be an object", f"messages[{i}]")
        role = m.get("role")
        if not TOOLS_ENABLED and (role in ("tool", "function") or any(m.get(f) for f in _M2_MESSAGE_FIELDS)):
            raise ApiError("unsupported_feature", "tool messages are not supported", param=f"messages[{i}]")
        if role not in _ROLES:
            raise _bad("role must be system, user or assistant", f"messages[{i}].role")
        content = m.get("content")
        if not isinstance(content, str):
            raise _bad("content must be a string", f"messages[{i}].content")
        clean.append({"role": role, "content": content})

    json_schema = _parse_response_format(body.get("response_format"))

    n = body.get("n")
    if n is not None and n != 1:
        raise _bad("n must be 1", "n")

    cap = output_caps[tier]
    mt = body.get("max_completion_tokens", body.get("max_tokens"))
    if mt is None:
        mt = cap
    elif isinstance(mt, bool) or not isinstance(mt, int) or mt < 1:
        raise _bad("max_tokens must be a positive integer", "max_tokens")
    elif mt > cap:
        raise _bad(f"max_tokens exceeds the {tier} output limit of {cap}", "max_tokens")

    stop = body.get("stop")
    if isinstance(stop, str):
        stop = [stop]
    if stop is not None and not (isinstance(stop, list) and len(stop) <= 4 and all(isinstance(s, str) for s in stop)):
        raise _bad("stop must be a string or a list of up to 4 strings", "stop")

    seed = body.get("seed")
    if seed is not None and (isinstance(seed, bool) or not isinstance(seed, int)):
        raise _bad("seed must be an integer", "seed")

    stream = body.get("stream", False)
    if not isinstance(stream, bool):
        raise _bad("stream must be a boolean", "stream")
    opts = body.get("stream_options") or {}
    if not isinstance(opts, dict):
        raise _bad("stream_options must be an object", "stream_options")
    include_usage = bool(opts.get("include_usage", False))
    if stream and json_schema is not None:
        # FR-3: a success must never carry invalid JSON, and a stream cannot be taken back (R-A-3).
        raise ApiError("unsupported_feature", "stream is not supported with response_format json_schema", param="stream")

    session_id = body.get("session_id", body.get("user"))
    if session_id is not None and not (isinstance(session_id, str) and _ID_RE.fullmatch(session_id)):
        raise _bad("session_id and user must be 1-64 characters of [A-Za-z0-9_-]", "session_id")

    req = ChatRequest(
        model=model_name,
        messages=clean,
        max_tokens=mt,
        temperature=_opt_number(body, "temperature", 0, 2),
        top_p=_opt_number(body, "top_p", 0, 1),
        stop=stop,
        seed=seed,
        json_schema=json_schema,
    )
    return ParsedChat(req, stream, include_usage, session_id)
