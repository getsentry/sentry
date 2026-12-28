from __future__ import annotations

from typing import Any

from rest_framework import serializers

from sentry.investigations.endpoints.validators import InvestigationStartValidator


def assert_valid(validator: serializers.Serializer[Any]) -> dict[str, Any]:
    assert validator.is_valid(), validator.errors
    return dict(validator.validated_data)


class TestInvestigationStartValidator:
    def test_accepts_an_agentic_manual_source(self) -> None:
        data = assert_valid(
            InvestigationStartValidator(
                data={
                    "source": {
                        "type": "manual",
                        "prompt": "Investigate checkout latency",
                        "timeRange": {
                            "start": "2025-01-01T00:00:00Z",
                            "end": "2025-01-01T01:00:00Z",
                        },
                        "seed": {"release": "example-release"},
                    }
                }
            )
        )

        assert "template_key" not in data
        assert data["source"]["seed"] == {"release": "example-release"}

    def test_rejects_duplicate_project_ids(self) -> None:
        validator = InvestigationStartValidator(
            data={"source": {"type": "manual", "prompt": "P"}, "projectIds": [1, 1]}
        )

        assert not validator.is_valid()
        assert "projectIds" in validator.errors

    def test_rejects_a_malformed_agentic_source(self) -> None:
        validator = InvestigationStartValidator(
            data={"title": "T", "source": {"type": "metric_open_period", "ref": {}}}
        )

        assert not validator.is_valid()
        assert "source" in validator.errors

    def test_rejects_template_parameters_for_an_agentic_source(self) -> None:
        validator = InvestigationStartValidator(
            data={"source": {"type": "manual"}, "parameters": {"environment": "prod"}}
        )

        assert not validator.is_valid()
        assert "parameters" in validator.errors

    def test_rejects_the_removed_mode_discriminator(self) -> None:
        validator = InvestigationStartValidator(
            data={"mode": "agentic", "source": {"type": "manual"}}
        )

        assert not validator.is_valid()
        assert "mode" in validator.errors

    def test_rejects_an_untrusted_breached_metric_snapshot(self) -> None:
        validator = InvestigationStartValidator(
            data={"source": {"type": "breached_metric", "projectIds": [1]}}
        )

        assert not validator.is_valid()
        assert "source" in validator.errors

    def test_rejects_untrusted_top_level_manual_source_fields(self) -> None:
        validator = InvestigationStartValidator(
            data={
                "source": {
                    "type": "manual",
                    "prompt": "Investigate latency",
                    "snapshot": {"monitor": {"name": "caller supplied"}},
                }
            }
        )

        assert not validator.is_valid()
        assert "source" in validator.errors

    def test_rejects_an_unordered_manual_time_range(self) -> None:
        validator = InvestigationStartValidator(
            data={
                "source": {
                    "type": "manual",
                    "timeRange": {
                        "start": "2025-01-01T02:00:00Z",
                        "end": "2025-01-01T01:00:00Z",
                    },
                }
            }
        )

        assert not validator.is_valid()
        assert "source" in validator.errors

    def test_rejects_non_object_seed_context(self) -> None:
        validator = InvestigationStartValidator(
            data={"source": {"type": "manual", "seed": ["not", "an", "object"]}}
        )

        assert not validator.is_valid()
        assert "source" in validator.errors

    def test_rejects_an_overlong_manual_prompt(self) -> None:
        validator = InvestigationStartValidator(
            data={"source": {"type": "manual", "prompt": "x" * 20_001}}
        )

        assert not validator.is_valid()
        assert "source" in validator.errors

    def test_rejects_a_null_manual_prompt(self) -> None:
        validator = InvestigationStartValidator(data={"source": {"type": "manual", "prompt": None}})

        assert not validator.is_valid()
        assert "source" in validator.errors

    def test_rejects_oversized_source_context(self) -> None:
        validator = InvestigationStartValidator(
            data={"source": {"type": "manual", "seed": {"context": "x" * 200_000}}}
        )

        assert not validator.is_valid()
        assert "source" in validator.errors

    def test_preserves_camel_case_keys_inside_the_source(self) -> None:
        data = assert_valid(
            InvestigationStartValidator(
                data={
                    "source": {
                        "type": "metric_open_period",
                        "ref": {"groupId": "1", "openPeriodId": "2"},
                    },
                }
            )
        )

        assert data["source"]["ref"] == {"groupId": "1", "openPeriodId": "2"}

    def test_requires_a_source(self) -> None:
        validator = InvestigationStartValidator(data={"title": "Latency spike"})

        assert not validator.is_valid()
        assert "source" in validator.errors

    def test_accepts_a_source_without_a_title(self) -> None:
        data = assert_valid(
            InvestigationStartValidator(
                data={"source": {"type": "manual", "prompt": "Investigate latency"}}
            )
        )

        assert data["source"]["prompt"] == "Investigate latency"
        assert "title" not in data
