from urllib.parse import unquote

from rest_framework import serializers

from sentry.models.organization import ORGANIZATION_NAME_MAX_LENGTH
from sentry.utils.markup import contains_markup_or_url

INVALID_ORGANIZATION_NAME = "Organization name cannot contain a URL or HTML."


def validate_organization_name(value: str) -> None:
    if contains_markup_or_url(unquote(value)):
        raise serializers.ValidationError(INVALID_ORGANIZATION_NAME)


class OrganizationNameField(serializers.CharField):
    """Validate a user-supplied organization name."""

    default_validators = [validate_organization_name]

    def __init__(self, *, required: bool = True) -> None:
        super().__init__(required=required, max_length=ORGANIZATION_NAME_MAX_LENGTH)
