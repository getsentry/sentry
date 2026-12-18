import msgspec

from sentry.api.serializers.project_key_inputs import DynamicSdkLoaderOptionsInput
from sentry.loader.dynamic_sdk_options import DynamicSdkLoaderOption
from sentry.testutils.cases import TestCase


class ProjectKeySerializerTest(TestCase):
    def test_dynamic_sdk_serializer_attrs(self) -> None:
        assert {
            field.encode_name for field in msgspec.structs.fields(DynamicSdkLoaderOptionsInput)
        } == {option.value for option in DynamicSdkLoaderOption}
