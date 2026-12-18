from unittest.mock import Mock

import msgspec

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
        schema = MsgspecStructSerializerExtension(ProjectKeyCreateInput).map_serializer(
            Mock(), "request"
        )

        assert set(schema["properties"]) == {"name", "rateLimit", "useCase"}
