"""Structured output (FR-3): the final text must parse and validate against the request schema.

Failure raises `structured_output_failed`; a success never carries invalid JSON. The error
names nothing from the output (P1 content is never written to errors or logs).
"""

from __future__ import annotations

import json
from typing import Any

from jsonschema.validators import validator_for

from .errors import ApiError


def validate_output(text: str, schema: dict[str, Any]) -> None:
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
