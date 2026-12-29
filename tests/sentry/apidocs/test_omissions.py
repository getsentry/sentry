from __future__ import annotations

from datetime import date
from typing import TypedDict

import pytest
from drf_spectacular.drainage import get_override
from drf_spectacular.utils import extend_schema_serializer
from rest_framework import serializers

from sentry.apidocs.omissions import (
    DEPRECATED_FIELDS_OVERRIDE,
    DEPRECATION_REASONS_OVERRIDE,
    OMISSION_REASONS_OVERRIDE,
    DeprecatedField,
    sentry_schema_serializer,
)


@sentry_schema_serializer(
    omit_from_public_schema={"internalOnly": "Untyped escape hatch; not public surface."}
)
class OmittingSerializer(serializers.Serializer):
    documented = serializers.CharField(help_text="A documented field.", required=False)
    internalOnly = serializers.DictField(required=False)


def test_omitted_field_lands_in_the_override_drf_spectacular_reads() -> None:
    # openapi.py filters serializer properties on this exact override.
    assert get_override(OmittingSerializer, "exclude_fields") == ["internalOnly"]


def test_documented_field_is_not_omitted() -> None:
    assert "documented" not in get_override(OmittingSerializer, "exclude_fields", [])


def test_reasons_are_recorded() -> None:
    reasons = get_override(OmittingSerializer, OMISSION_REASONS_OVERRIDE)
    assert reasons == {"internalOnly": "Untyped escape hatch; not public surface."}


def test_legacy_exclude_fields_still_honored() -> None:
    @extend_schema_serializer(exclude_fields=["legacy"])
    class LegacySerializer(serializers.Serializer):
        legacy = serializers.CharField(required=False)

    assert get_override(LegacySerializer, "exclude_fields") == ["legacy"]
    assert get_override(LegacySerializer, OMISSION_REASONS_OVERRIDE) is None


def test_stacked_decorators_merge_rather_than_clobber() -> None:
    @sentry_schema_serializer(omit_from_public_schema={"new": "A stated reason."})
    @extend_schema_serializer(exclude_fields=["legacy"])
    class StackedSerializer(serializers.Serializer):
        legacy = serializers.CharField(required=False)
        new = serializers.CharField(required=False)

    assert sorted(get_override(StackedSerializer, "exclude_fields")) == ["legacy", "new"]


def test_subclass_inherits_without_mutating_parent() -> None:
    @sentry_schema_serializer(omit_from_public_schema={"childOnly": "A stated reason."})
    class Child(OmittingSerializer):
        childOnly = serializers.CharField(required=False)

    assert sorted(get_override(Child, "exclude_fields")) == ["childOnly", "internalOnly"]
    assert get_override(OmittingSerializer, "exclude_fields") == ["internalOnly"]


@pytest.mark.parametrize("reason", ["", "   ", "\n"])
def test_blank_reason_is_rejected(reason: str) -> None:
    with pytest.raises(ValueError) as excinfo:
        sentry_schema_serializer(omit_from_public_schema={"field": reason})
    assert "field" in str(excinfo.value)
    assert "help_text" in str(excinfo.value)


def test_empty_mapping_is_rejected() -> None:
    with pytest.raises(ValueError):
        sentry_schema_serializer(omit_from_public_schema={})


def test_deprecate_fields_is_passed_through() -> None:
    @sentry_schema_serializer(
        omit_from_public_schema={"hidden": "A stated reason."}, deprecate_fields=["legacy"]
    )
    class DeprecatingSerializer(serializers.Serializer):
        hidden = serializers.CharField(required=False)
        legacy = serializers.CharField(required=False)

    assert get_override(DeprecatingSerializer, "exclude_fields") == ["hidden"]
    assert get_override(DeprecatingSerializer, "deprecate_fields") == ["legacy"]


def test_deprecate_fields_merges_with_a_stacked_decorator() -> None:
    @sentry_schema_serializer(
        omit_from_public_schema={"hidden": "A stated reason."}, deprecate_fields=["new"]
    )
    @extend_schema_serializer(deprecate_fields=["old"])
    class StackedDeprecating(serializers.Serializer):
        hidden = serializers.CharField(required=False)
        old = serializers.CharField(required=False)
        new = serializers.CharField(required=False)

    assert sorted(get_override(StackedDeprecating, "deprecate_fields")) == ["new", "old"]


def test_omitting_without_deprecating_sets_no_deprecate_override() -> None:
    assert get_override(OmittingSerializer, "deprecate_fields") is None


class _RoleBase(TypedDict):
    orgRole: str


class _Member(_RoleBase):
    role: str


def test_a_deprecated_field_records_its_declaration_and_reason() -> None:
    field = DeprecatedField("Use orgRole.", replacement="orgRole", date=date(2027, 3, 1))

    sentry_schema_serializer(deprecate={"role": field})(_Member)

    assert get_override(_Member, DEPRECATED_FIELDS_OVERRIDE) == {"role": field}
    assert get_override(_Member, DEPRECATION_REASONS_OVERRIDE) == {"role": "Use orgRole."}


def test_a_replacement_from_a_base_typed_dict_is_accepted() -> None:
    class Member(_RoleBase):
        role: str

    sentry_schema_serializer(
        deprecate={"role": DeprecatedField("Use orgRole.", replacement="orgRole")}
    )(Member)

    assert get_override(Member, "deprecate_fields") == ["role"]


def test_a_replacement_that_isnt_a_field_is_rejected() -> None:
    class Member(_RoleBase):
        role: str

    decorator = sentry_schema_serializer(
        deprecate={"role": DeprecatedField("Use orgRole.", replacement="orgRoll")}
    )
    with pytest.raises(ValueError) as exc:
        decorator(Member)
    assert "'orgRoll', which isn't a field of Member" in str(exc.value)


@pytest.mark.parametrize("replacement", ["teamRoles[].role", "GET /members/"])
def test_a_replacement_that_isnt_a_plain_field_name_is_rejected(replacement: str) -> None:
    with pytest.raises(ValueError) as exc:
        sentry_schema_serializer(
            deprecate={"role": DeprecatedField("Use orgRole.", replacement=replacement)}
        )
    assert "not nested paths or endpoints" in str(exc.value)


@pytest.mark.parametrize("no_replacement_reason", [None, "", "   "])
def test_no_replacement_needs_a_reason(no_replacement_reason: str | None) -> None:
    field = DeprecatedField(
        "Going away.", replacement=None, no_replacement_reason=no_replacement_reason
    )
    with pytest.raises(ValueError) as exc:
        sentry_schema_serializer(deprecate={"role": field})
    assert "needs a no_replacement_reason" in str(exc.value)


def test_a_replacement_and_a_no_replacement_reason_are_rejected_together() -> None:
    field = DeprecatedField(
        "Use orgRole.", replacement="orgRole", no_replacement_reason="Nothing replaces it."
    )
    with pytest.raises(ValueError) as exc:
        sentry_schema_serializer(deprecate={"role": field})
    assert "can't also have a no_replacement_reason" in str(exc.value)


def test_a_request_serializer_checks_the_replacement_against_its_fields() -> None:
    @sentry_schema_serializer(
        deprecate={"old_name": DeprecatedField("Use name.", replacement="name")}
    )
    class Renaming(serializers.Serializer):
        name = serializers.CharField(required=False)
        old_name = serializers.CharField(required=False)

    assert get_override(Renaming, "deprecate_fields") == ["old_name"]


def test_a_date_on_a_request_serializer_is_rejected() -> None:
    decorator = sentry_schema_serializer(
        deprecate={
            "old_name": DeprecatedField("Use name.", replacement="name", date=date(2027, 3, 1))
        }
    )
    with pytest.raises(ValueError) as exc:

        @decorator
        class Renaming(serializers.Serializer):
            name = serializers.CharField(required=False)
            old_name = serializers.CharField(required=False)

    assert "request fields have no brownout yet" in str(exc.value)
