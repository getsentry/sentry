from __future__ import annotations

import re
from collections.abc import Mapping, MutableMapping, Sequence
from datetime import datetime
from typing import Any, TypedDict

from django.contrib.auth.models import AnonymousUser
from django.db import IntegrityError, router, transaction
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied

from sentry import features
from sentry.api.serializers import Serializer, register
from sentry.api.serializers.rest_framework import CamelSnakeSerializer
from sentry.api.serializers.rest_framework.project import ProjectField
from sentry.auth.principal import acting_user_id, has_user
from sentry.exceptions import InvalidSearchQuery
from sentry.models.project import Project
from sentry.search.events.types import SnubaParams
from sentry.seer.seer_setup import has_seer_access_with_detail
from sentry.telemetry_classifiers.compile import (
    CompiledClassifier,
    compile_classifier,
    get_compiled_classifier,
)
from sentry.telemetry_classifiers.datasets import compile_filter
from sentry.telemetry_classifiers.definitions import (
    InvalidClassifierDefinition,
    resolve_classifier_definition,
    resolve_prebuilt_definition,
)
from sentry.telemetry_classifiers.models import TelemetryClassifier
from sentry.telemetry_classifiers.prebuilt import PREBUILT_CLASSIFIERS
from sentry.telemetry_classifiers.types import (
    Dataset,
    PrebuiltClassifier,
    TelemetryClassifierOutputType,
    TelemetryClassifierStatus,
)
from sentry.users.api.serializers.user import UserSerializerResponse
from sentry.users.models.user import User
from sentry.users.services.user.model import RpcUser
from sentry.users.services.user.service import user_service

RESULT_ATTRIBUTE_PATTERN = re.compile(r"\A[a-z0-9_]+(\.[a-z0-9_]+)*\Z")
RESULT_ATTRIBUTE_TAKEN = "Another classifier in this project uses this attribute."
CUSTOM_PROMPT_MAX_LENGTH = 2_000
CUSTOM_CLASSIFIER_DATASETS = [Dataset.CONVERSATION.value]


class TelemetryClassifierResponse(TypedDict):
    id: str
    projectId: str
    name: str
    resultAttribute: str
    dataset: Dataset
    filterQuery: str
    status: TelemetryClassifierStatus
    prebuiltClassifierKey: str | None
    prebuiltClassifierName: str | None
    prebuiltClassifierDescription: str | None
    naturalLanguagePrompt: str | None
    outputType: TelemetryClassifierOutputType
    binaryThreshold: float | None
    createdBy: UserSerializerResponse | None
    dateAdded: datetime
    dateUpdated: datetime


@register(TelemetryClassifier)
class TelemetryClassifierSerializer(Serializer[TelemetryClassifierResponse]):
    def get_attrs(
        self,
        item_list: Sequence[TelemetryClassifier],
        user: User | RpcUser | AnonymousUser,
        **kwargs: Any,
    ) -> MutableMapping[TelemetryClassifier, dict[str, Any]]:
        creator_ids = {c.created_by_id for c in item_list if c.created_by_id is not None}
        serialized_users = (
            {
                u["id"]: u
                for u in user_service.serialize_many(
                    filter={"user_ids": list(creator_ids)},
                    as_user=user if has_user(user) else None,
                )
            }
            if creator_ids
            else {}
        )
        return {
            classifier: {"createdBy": serialized_users.get(str(classifier.created_by_id))}
            for classifier in item_list
        }

    def serialize(
        self,
        obj: TelemetryClassifier,
        attrs: Mapping[str, Any],
        user: User | RpcUser | AnonymousUser,
        **kwargs: Any,
    ) -> TelemetryClassifierResponse:
        definition = resolve_classifier_definition(obj)
        prebuilt = PREBUILT_CLASSIFIERS.get(definition.key)
        return {
            "id": str(obj.id),
            "projectId": str(obj.project_id),
            "name": obj.name,
            "resultAttribute": obj.result_attribute,
            "dataset": Dataset(obj.dataset),
            "filterQuery": obj.filter_query,
            "status": TelemetryClassifierStatus(obj.status),
            "prebuiltClassifierKey": obj.prebuilt_classifier_key,
            "prebuiltClassifierName": prebuilt.name if prebuilt else None,
            "prebuiltClassifierDescription": prebuilt.description if prebuilt else None,
            "naturalLanguagePrompt": obj.natural_language_prompt,
            "outputType": definition.output_type,
            "binaryThreshold": definition.binary_threshold,
            "createdBy": attrs["createdBy"],
            "dateAdded": obj.date_added,
            "dateUpdated": obj.date_updated,
        }


class PrebuiltClassifierResponse(TypedDict):
    key: str
    dataset: Dataset
    outputType: TelemetryClassifierOutputType
    binaryThreshold: float | None
    name: str
    description: str
    resultAttribute: str


class PrebuiltClassifierSerializer(Serializer[PrebuiltClassifierResponse]):
    def serialize(
        self,
        obj: PrebuiltClassifier,
        attrs: Mapping[str, Any],
        user: User | RpcUser | AnonymousUser,
        **kwargs: Any,
    ) -> PrebuiltClassifierResponse:
        return {
            "key": obj.key,
            "dataset": obj.dataset,
            "outputType": obj.output_type,
            "binaryThreshold": obj.binary_threshold,
            "name": obj.name,
            "description": obj.description,
            "resultAttribute": obj.result_attribute,
        }


class TelemetryClassifierBaseRequestSerializer(CamelSnakeSerializer[TelemetryClassifier]):
    """What a classifier matches and which telemetry it runs on, for creating or previewing one."""

    source_fields: Mapping[str, str] = {
        "prebuilt_classifier_key": "prebuiltClassifierKey",
        "compile_id": "compileId",
    }

    project = ProjectField(
        # Any member who can read the project may create a classifier on it for now.
        scope="project:read",
        id_allowed=True,
        help_text="The ID or slug of the project the classifier runs on.",
    )
    dataset = serializers.ChoiceField(choices=Dataset.choices)
    filter_query = serializers.CharField(
        required=False,
        allow_blank=True,
        default="",
        help_text="Search query selecting the telemetry to classify.",
    )
    prebuilt_classifier_key = serializers.ChoiceField(
        choices=list(PREBUILT_CLASSIFIERS),
        required=False,
        help_text="Key of the prebuilt classifier to run.",
    )
    compile_id = serializers.CharField(
        max_length=64,
        required=False,
        help_text="ID of a compiled custom prompt, returned by the compile endpoint.",
    )

    def validate_prebuilt_classifier_key(self, key: str) -> str:
        prebuilt = PREBUILT_CLASSIFIERS[key]
        if not prebuilt.is_visible(self.context["organization"], self.context["request"].user):
            # Same error as an unknown key, so unreleased classifiers aren't revealed.
            self.fields["prebuilt_classifier_key"].fail("invalid_choice", input=key)
        return key

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if len(self.source_fields.keys() & attrs.keys()) != 1:
            *names, last_name = self.source_fields.values()
            raise serializers.ValidationError(
                f"Pass exactly one of {', '.join(names)} or {last_name}."
            )
        if "prebuilt_classifier_key" in attrs:
            self._validate_prebuilt(attrs)
        else:
            self._validate_custom(attrs)

        snuba_params = SnubaParams(
            projects=[attrs["project"]], organization=self.context["organization"]
        )
        try:
            compile_filter(attrs["dataset"], attrs["filter_query"], snuba_params)
        except InvalidSearchQuery as error:
            raise serializers.ValidationError({"filter_query": str(error)})

        return attrs

    def _validate_prebuilt(self, attrs: dict[str, Any]) -> None:
        try:
            resolve_prebuilt_definition(attrs["prebuilt_classifier_key"], attrs["dataset"])
        except InvalidClassifierDefinition as error:
            raise serializers.ValidationError({"prebuilt_classifier_key": str(error)})

    def _validate_custom(self, attrs: dict[str, Any]) -> None:
        organization = self.context["organization"]
        if not features.has(
            "organizations:classifiers-custom", organization, actor=self.context["request"].user
        ):
            raise serializers.ValidationError("Custom classifiers aren't available.")
        has_access, detail = has_seer_access_with_detail(organization)
        if not has_access:
            raise PermissionDenied(detail)
        if attrs["dataset"] not in CUSTOM_CLASSIFIER_DATASETS:
            raise serializers.ValidationError(
                {"dataset": "Custom classifiers don't support this dataset."}
            )

        if "compile_id" in attrs:
            compiled = get_compiled_classifier(attrs.pop("compile_id"), attrs["project"])
            if compiled is None:
                raise serializers.ValidationError(
                    {"compile_id": "This compiled prompt doesn't exist or has expired."}
                )
            if compiled.dataset != attrs["dataset"]:
                raise serializers.ValidationError(
                    {"dataset": "The prompt was compiled for another dataset."}
                )
            attrs["compiled"] = compiled


class PreviewClassifierRequestSerializer(TelemetryClassifierBaseRequestSerializer):
    """A classifier to run without saving it, so it needs no name or result attribute."""


class TelemetryClassifierRequestSerializer(TelemetryClassifierBaseRequestSerializer):
    source_fields = {
        **TelemetryClassifierBaseRequestSerializer.source_fields,
        "natural_language_prompt": "naturalLanguagePrompt",
    }

    name = serializers.CharField(
        max_length=256,
        required=False,
        help_text="Required for prebuilt classifiers. Custom ones default to a suggested name.",
    )
    result_attribute = serializers.RegexField(
        RESULT_ATTRIBUTE_PATTERN,
        max_length=256,
        required=False,
        help_text=(
            "The attribute the classifier writes its result to, without the enrichment prefix. "
            "Must be unique per project. Required for prebuilt classifiers. Custom ones default "
            "to a suggested attribute."
        ),
        error_messages={
            "invalid": "Use lowercase letters, numbers, and underscores, separated by dots."
        },
    )
    status = serializers.ChoiceField(
        choices=TelemetryClassifierStatus.choices,
        default=TelemetryClassifierStatus.ENABLED,
    )
    natural_language_prompt = serializers.CharField(
        max_length=CUSTOM_PROMPT_MAX_LENGTH,
        required=False,
        help_text="A custom prompt to compile and run, without compiling it first.",
    )

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        attrs = super().validate(attrs)
        if "result_attribute" in attrs and _is_result_attribute_taken(
            attrs["project"], attrs["result_attribute"]
        ):
            raise serializers.ValidationError({"result_attribute": RESULT_ATTRIBUTE_TAKEN})

        return attrs

    def _validate_prebuilt(self, attrs: dict[str, Any]) -> None:
        missing = {"name", "result_attribute"} - attrs.keys()
        if missing:
            raise serializers.ValidationError(
                {field: "This field is required." for field in missing}
            )
        super()._validate_prebuilt(attrs)

    def create(self, validated_data: dict[str, Any]) -> TelemetryClassifier:
        user_id = acting_user_id(self.context["request"].user)
        compiled: CompiledClassifier | None = validated_data.pop("compiled", None)
        if "natural_language_prompt" in validated_data:
            # Compiled here rather than in validate(), which would reshape the rejection.
            compiled = compile_classifier(
                validated_data["natural_language_prompt"],
                validated_data["dataset"],
                validated_data["project"],
                user_id,
            )
        if compiled is not None:
            validated_data = self._with_compiled(validated_data, compiled)
        try:
            with transaction.atomic(router.db_for_write(TelemetryClassifier)):
                return TelemetryClassifier.objects.create(**validated_data, created_by_id=user_id)
        except IntegrityError:
            if _is_result_attribute_taken(
                validated_data["project"], validated_data["result_attribute"]
            ):
                raise serializers.ValidationError({"resultAttribute": [RESULT_ATTRIBUTE_TAKEN]})
            raise

    def _with_compiled(
        self, validated_data: dict[str, Any], compiled: CompiledClassifier
    ) -> dict[str, Any]:
        data = {
            "name": compiled.name,
            "result_attribute": compiled.result_attribute,
            **validated_data,
            "natural_language_prompt": compiled.natural_language_prompt,
            "compiled_prompt": compiled.compiled_prompt.dict(),
            "output_type": compiled.compiled_prompt.output_type,
        }
        if not data["result_attribute"]:
            raise serializers.ValidationError({"resultAttribute": ["This field is required."]})
        return data


def _is_result_attribute_taken(project: Project, result_attribute: str) -> bool:
    return TelemetryClassifier.objects.filter(
        project=project, result_attribute=result_attribute
    ).exists()


class CompileClassifierResponse(TypedDict):
    compileId: str
    outputType: TelemetryClassifierOutputType
    name: str
    resultAttribute: str


class CompileClassifierRequestSerializer(CamelSnakeSerializer[Any]):
    project = ProjectField(
        # Any member who can read the project may create a classifier on it for now.
        scope="project:read",
        id_allowed=True,
        help_text="The ID or slug of the project the classifier will run on.",
    )
    dataset = serializers.ChoiceField(choices=CUSTOM_CLASSIFIER_DATASETS)
    natural_language_prompt = serializers.CharField(
        max_length=CUSTOM_PROMPT_MAX_LENGTH,
        help_text="Describes what the classifier should match, in the customer's own words.",
    )


class TelemetryClassifierUpdateRequestSerializer(CamelSnakeSerializer[TelemetryClassifier]):
    name = serializers.CharField(max_length=256, required=False)
    status = serializers.ChoiceField(choices=TelemetryClassifierStatus.choices, required=False)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        # TODO: Allow editing the classifier definition, not just its name and status.
        if self.initial_data.keys() - {"name", "status"}:
            raise serializers.ValidationError("Only name and status can be updated.")

        return attrs

    def update(
        self, instance: TelemetryClassifier, validated_data: dict[str, Any]
    ) -> TelemetryClassifier:
        instance.name = validated_data.get("name", instance.name)
        instance.status = validated_data.get("status", instance.status)
        instance.save()
        return instance
