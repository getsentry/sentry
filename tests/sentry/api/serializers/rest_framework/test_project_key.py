import msgspec
from drf_spectacular.openapi import AutoSchema
from drf_spectacular.plumbing import ComponentRegistry

from sentry.api.serializers.project_key_inputs import (
    DynamicSdkLoaderOptionsInput,
    ProjectKeyCreateInput,
)
from sentry.apidocs.extensions import MsgspecStructSerializerExtension
from sentry.loader.dynamic_sdk_options import DynamicSdkLoaderOption
from sentry.testutils.cases import TestCase


class ProjectKeySerializerTest(TestCase):
    def test_dynamic_sdk_serializer_attrs(self) -> None:
        assert {
            field.encode_name for field in msgspec.structs.fields(DynamicSdkLoaderOptionsInput)
        } == {option.value for option in DynamicSdkLoaderOption}

    def test_project_key_create_schema_omits_key_material(self) -> None:
        auto_schema = AutoSchema()
        auto_schema.registry = ComponentRegistry()
        schema = MsgspecStructSerializerExtension(ProjectKeyCreateInput).map_serializer(
            auto_schema, "request"
        )

        assert set(schema["properties"]) == {"name", "rateLimit", "useCase"}
        assert schema["properties"]["rateLimit"] == {"$ref": "#/components/schemas/RateLimit"}
