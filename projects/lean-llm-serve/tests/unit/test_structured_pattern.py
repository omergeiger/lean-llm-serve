"""ReDoS close-out: `pattern` and `patternProperties` are refused (documented in structured.py)."""

import time

import pytest

from conftest import P0
from lean_llm_serve.errors import ApiError
from lean_llm_serve.structured import reject_regex_keywords

EVIL = "^(a+)+$"


@pytest.mark.parametrize(
    "schema",
    [
        {"type": "string", "pattern": EVIL},
        {"type": "object", "properties": {"x": {"type": "string", "pattern": EVIL}}},
        {"type": "object", "patternProperties": {EVIL: {"type": "string"}}},
        {"type": "array", "items": {"anyOf": [{"type": "integer"}, {"pattern": EVIL}]}},
        {"$defs": {"s": {"pattern": EVIL}}, "$ref": "#/$defs/s"},
        {"type": "object", "properties": {"a": {"type": "object", "properties": {"b": {"pattern": EVIL}}}}},
    ],
)
def test_pattern_keywords_are_refused_anywhere(schema):
    with pytest.raises(ApiError) as e:
        reject_regex_keywords(schema)
    assert e.value.code == "unsupported_feature" and e.value.param == "response_format"


def test_property_named_pattern_and_enum_values_are_data_not_keywords():
    schema = {
        "type": "object",
        "properties": {"pattern": {"type": "string", "enum": ["pattern", "patternProperties"]}},
        "required": ["pattern"],
        "default": {"pattern": "x"},
    }
    reject_regex_keywords(schema)  # no raise


def test_excessive_nesting_is_refused_not_a_500():
    schema: dict = {}
    cur = schema
    for _ in range(100):
        cur["items"] = {}
        cur = cur["items"]
    with pytest.raises(ApiError):
        reject_regex_keywords(schema)


def test_api_refuses_pattern_before_any_engine_work(client):
    body = {
        "messages": [{"role": "user", "content": "hi"}],
        "response_format": {"type": "json_schema", "json_schema": {"schema": {"type": "string", "pattern": EVIL}}},
    }
    t = time.monotonic()
    r = client.post("/v1/chat/completions", json=body, headers=P0)
    assert r.status_code == 400 and r.json()["error"]["code"] == "unsupported_feature"
    assert time.monotonic() - t < 1.0


@pytest.mark.parametrize(
    "schema",
    [
        {"$ref": "#/const", "const": {"pattern": EVIL}},
        {"properties": {"a": {"enum": [{"pattern": EVIL}]}, "b": {"$ref": "#/properties/a/enum/0"}}},
        {"$ref": "#/default", "default": {"patternProperties": {EVIL: {}}}},
        {"$ref": "#/examples/0", "examples": [{"pattern": EVIL}]},
    ],
)
def test_ref_into_data_cannot_smuggle_a_pattern(schema):
    # Before the fix these passed the scan and jsonschema ran the regex on model output.
    with pytest.raises(ApiError) as e:
        reject_regex_keywords(schema)
    assert e.value.code == "unsupported_feature"


def test_ref_without_data_keywords_is_still_fine():
    reject_regex_keywords({"$defs": {"s": {"type": "string"}}, "properties": {"a": {"$ref": "#/$defs/s"}}})


# -- R17 (AD-60): output nesting cap before json.loads and the schema walk ----------------------------


def test_output_nested_deeper_than_16_is_structured_output_failed_not_a_500():
    from lean_llm_serve.structured import validate_output

    schema = {"$defs": {"n": {"type": "array", "items": {"$ref": "#/$defs/n"}}}, "$ref": "#/$defs/n"}
    validate_output("[" * 16 + "]" * 16, schema)  # exactly 16 deep is accepted
    for depth in (17, 5000, 200_000):  # 200000 made json.loads raise RecursionError before the cap
        with pytest.raises(ApiError) as e:
            validate_output("[" * depth + "]" * depth, schema)
        assert e.value.code == "structured_output_failed"


def test_depth_cap_ignores_brackets_inside_strings_and_escapes():
    from lean_llm_serve.structured import validate_output

    text = '{"a": "' + "[" * 100 + '\\" ' + "{" * 100 + '"}'
    validate_output(text, {"type": "object"})


def test_depth_cap_bounds_an_anyof_blowup_input():
    from lean_llm_serve.structured import validate_output

    branch = {"$ref": "#/$defs/n"}
    schema = {
        "$defs": {"n": {"anyOf": [{"type": "integer"}, {"type": "array", "items": {"anyOf": [branch, branch]}}]}},
        "$ref": "#/$defs/n",
    }
    t0 = time.monotonic()
    with pytest.raises(ApiError):
        validate_output("[" * 40 + '"x"' + "]" * 40, schema)  # unbounded this takes hours (2.5x per level)
    assert time.monotonic() - t0 < 1
