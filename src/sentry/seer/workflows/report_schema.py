"""The JSON Schema subset shared with Seer's automation_prompt_sections one-shot."""

from __future__ import annotations

from typing import Any

from jsonschema import Draft202012Validator
from pydantic import BaseModel, Field, StrictStr, validator

from sentry.utils.json import JSONEncoder

# PostgreSQL jsonb may reorder object keys. Keep the prompt stable across cache hits.
_SCHEMA_ENCODER = JSONEncoder(
    ensure_ascii=False, allow_nan=False, separators=(",", ":"), sort_keys=True
)
# Validate against the built-in meta-schema without enabling optional format checks
# such as compiling patterns. Only the keywords below can reach the report.
_META_SCHEMA = Draft202012Validator(Draft202012Validator.META_SCHEMA)
_OUTPUT_KEYWORDS = {
    "object": {"properties", "required", "additionalProperties"},
    "array": {"items", "minItems", "maxItems"},
    "string": {"enum", "minLength", "maxLength"},
    "integer": {"enum", "minimum", "maximum"},
    "number": {"enum", "minimum", "maximum"},
    "boolean": {"enum"},
}


def validate_output_schema(schema: dict[str, Any]) -> None:
    """Accept a bounded, self-contained subset of JSON Schema for automation reports."""
    if not isinstance(schema, dict) or schema.get("type") != "object":
        raise ValueError("The report schema must describe an object")
    try:
        encoded = _SCHEMA_ENCODER.encode(schema)
        if len(encoded.encode()) > 8192:
            raise ValueError("The report schema exceeds 8192 bytes")
        if r"\u0000" in encoded:
            raise ValueError("The report schema cannot contain null characters")
        if not _META_SCHEMA.is_valid(schema):
            raise ValueError("Invalid JSON Schema")
    except RecursionError as exc:
        raise ValueError("Invalid report schema") from exc

    property_count = 0

    def check(node: dict[str, Any], depth: int) -> None:
        nonlocal property_count
        if depth > 6 or not isinstance(node, dict):
            raise ValueError("Expected a schema object within six levels")
        kind = node.get("type")
        if not isinstance(kind, str) or kind not in _OUTPUT_KEYWORDS:
            raise ValueError("Unsupported report type")
        if node.keys() - {"type", "title", "description"} - _OUTPUT_KEYWORDS[kind]:
            raise ValueError("Unsupported report keyword")

        if kind == "object":
            properties = node.get("properties")
            if not properties or node.get("additionalProperties", False) is not False:
                raise ValueError("Report objects need named properties")
            if not set(node.get("required", ())) <= properties.keys():
                raise ValueError("Required properties must be declared")
            property_count += len(properties)
            if property_count > 32:
                raise ValueError("The report schema exceeds 32 properties")
            for child in properties.values():
                check(child, depth + 1)
        elif kind == "array":
            if "items" not in node:
                raise ValueError("Report arrays need an item schema")
            check(node["items"], depth + 1)
        elif "enum" in node:
            choices = node["enum"]
            scalar = Draft202012Validator({k: v for k, v in node.items() if k != "enum"})
            if (
                not choices
                or not all(scalar.is_valid(v) for v in choices)
                or len(set(choices)) != len(choices)
            ):
                raise ValueError("Enum values must be distinct and match the property schema")

        for low, high in (
            ("minimum", "maximum"),
            ("minItems", "maxItems"),
            ("minLength", "maxLength"),
        ):
            if low in node and high in node and node[low] > node[high]:
                raise ValueError("The lower bound exceeds the upper bound")

    check(schema, 1)


class AutomationReportSchema(BaseModel):
    """The report's ordered headings and the fields to cover across them."""

    reportSections: list[StrictStr] = Field(min_items=1, max_items=6)
    outputSchema: dict[str, Any]

    class Config:
        extra = "forbid"

    @validator("outputSchema", pre=True)
    def validate_schema(cls, schema: dict[str, Any]) -> dict[str, Any]:
        validate_output_schema(schema)
        return schema

    @validator("reportSections")
    def validate_sections(cls, headings: list[str]) -> list[str]:
        headings = [heading.strip() for heading in headings]
        if any(
            not (1 <= len(h) <= 100) or len(h.splitlines()) != 1 or "\x00" in h for h in headings
        ):
            raise ValueError("Headings must be single lines of 1 to 100 characters")
        if len(set(headings)) != len(headings):
            raise ValueError("Headings must be unique")
        return headings

    def layout_json(self, *, compact: bool) -> str:
        layout = self.dict()
        if compact:
            _drop_annotations(layout["outputSchema"])
        # Generated text cannot close the layout block.
        return _SCHEMA_ENCODER.encode(layout).replace("<", r"\u003c").replace(">", r"\u003e")


def _drop_annotations(node: dict[str, Any]) -> None:
    # Only visit schema nodes. A property can itself be named "title" or "description".
    node.pop("title", None)
    node.pop("description", None)
    for child in node.get("properties", {}).values():
        _drop_annotations(child)
    if "items" in node:
        _drop_annotations(node["items"])
