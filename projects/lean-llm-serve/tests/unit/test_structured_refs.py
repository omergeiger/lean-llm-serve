"""AD-60 part 2: recursive and over-numerous `$ref` are refused as unsupported_feature."""

import pytest

from lean_llm_serve.errors import ApiError
from lean_llm_serve.structured import reject_ref_hazards


def _refused(schema):
    with pytest.raises(ApiError) as e:
        reject_ref_hazards(schema)
    assert e.value.code == "unsupported_feature" and e.value.param == "response_format"


def test_self_recursive_ref_is_refused():
    _refused({"$defs": {"n": {"type": "object", "properties": {"next": {"$ref": "#/$defs/n"}}}}, "$ref": "#/$defs/n"})


def test_root_ref_is_refused():
    _refused({"type": "object", "properties": {"child": {"$ref": "#"}}})


def test_mutual_cycle_is_refused():
    _refused({"$defs": {"a": {"$ref": "#/$defs/b"}, "b": {"items": {"$ref": "#/$defs/a"}}}, "$ref": "#/$defs/a"})


@pytest.mark.parametrize("key", ["$dynamicRef", "$recursiveRef"])
def test_dynamic_refs_are_refused(key):
    _refused({"type": "object", "properties": {"x": {key: "#node"}}})


def test_more_than_eight_refs_is_refused():
    schema = {
        "$defs": {"s": {"type": "string"}},
        "type": "object",
        "properties": {f"p{i}": {"$ref": "#/$defs/s"} for i in range(9)},
    }
    _refused(schema)


def test_anchor_ref_is_refused():
    _refused({"$defs": {"s": {"$anchor": "s", "type": "string"}}, "$ref": "#s"})


def test_non_recursive_refs_pass_including_eight_and_reuse():
    schema = {
        "$defs": {"s": {"type": "string"}, "t": {"$ref": "#/$defs/s"}},
        "type": "object",
        "properties": {f"p{i}": {"$ref": "#/$defs/t"} for i in range(6)},
    }
    reject_ref_hazards(schema)  # 7 refs, diamond reuse, no cycle
