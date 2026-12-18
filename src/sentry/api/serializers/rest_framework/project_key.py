from rest_framework import serializers

from sentry.api.fields.empty_integer import EmptyIntegerField
from sentry.apidocs.omissions import sentry_schema_serializer
from sentry.models.projectkey import UseCase


class RateLimitSerializer(serializers.Serializer):
    """
    Applies a rate limit to cap the number of errors accepted during a given time window. To
    disable entirely set `rateLimit` to null.
    ```json
    {
        "rateLimit": {
            "window": 7200, // time in seconds
            "count": 1000 // error cap
        }
    }
    ```
    """

    count = EmptyIntegerField(min_value=0, required=False, allow_null=True)
    window = EmptyIntegerField(min_value=0, max_value=60 * 60 * 24, required=False, allow_null=True)


@sentry_schema_serializer(
    omit_from_public_schema={
        "public": "Lets a caller supply existing DSN key material; used by relocation and import, not by general clients.",
        "secret": "Lets a caller supply existing DSN key material; used by relocation and import, not by general clients.",
    }
)
class ProjectKeyPostSerializer(serializers.Serializer):
    name = serializers.CharField(
        help_text="The optional name of the key. If not provided it will be automatically generated.",
        max_length=64,
        required=False,
        allow_blank=True,
        allow_null=True,
    )
    rateLimit = RateLimitSerializer(
        required=False,
    )
    public = serializers.RegexField(r"^[a-f0-9]{32}$", required=False, allow_null=True)
    secret = serializers.RegexField(r"^[a-f0-9]{32}$", required=False, allow_null=True)
    useCase = serializers.ChoiceField(
        choices=[(v.value, v.value) for v in UseCase],
        default=UseCase.USER.value,
        required=False,
    )
