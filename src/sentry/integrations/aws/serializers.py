from typing import TypedDict

from rest_framework.exceptions import ValidationError
from rest_framework.fields import CharField, ChoiceField

from sentry.api.serializers.rest_framework.base import CamelSnakeSerializer
from sentry.integrations.aws.client import (
    AWS_ACCOUNT_ID_MESSAGE,
    AWS_ACCOUNT_ID_OR_ROLE_ARN_MESSAGE,
    AWS_ACCOUNT_ID_RE,
    AWS_MCP_REGIONS,
    AWS_ROLE_ARN_MESSAGE,
    parse_role_arn,
)
from sentry.shared_integrations.exceptions import IntegrationConfigurationError


class AwsRoleInput(TypedDict):
    role_arn: str
    region: str


class AwsRoleSerializer(CamelSnakeSerializer[AwsRoleInput]):
    role_arn = CharField(max_length=2048)
    region = ChoiceField(choices=AWS_MCP_REGIONS)

    def validate_role_arn(self, value: str) -> str:
        try:
            return parse_role_arn(value)
        except IntegrationConfigurationError:
            raise ValidationError(AWS_ROLE_ARN_MESSAGE) from None


class AwsSetupRoleInput(TypedDict, total=False):
    role_arn: str
    account_id: str
    region: str


class AwsSetupRoleSerializer(CamelSnakeSerializer[AwsSetupRoleInput]):
    """Setup takes the AWS account ID, from which Sentry derives the role ARN. A full
    role ARN is still accepted, for roles created before the role had a fixed name."""

    role_arn = CharField(max_length=2048, required=False)
    account_id = CharField(max_length=12, required=False)
    region = ChoiceField(choices=AWS_MCP_REGIONS)

    def validate_role_arn(self, value: str) -> str:
        try:
            return parse_role_arn(value)
        except IntegrationConfigurationError:
            raise ValidationError(AWS_ROLE_ARN_MESSAGE) from None

    def validate_account_id(self, value: str) -> str:
        value = value.strip()
        if not AWS_ACCOUNT_ID_RE.fullmatch(value):
            raise ValidationError(AWS_ACCOUNT_ID_MESSAGE)
        return value

    def validate(self, attrs: AwsSetupRoleInput) -> AwsSetupRoleInput:
        # Keyed on accountId, not non_field_errors, so the setup form shows it.
        if "role_arn" in attrs and "account_id" in attrs:
            raise ValidationError({"account_id": [AWS_ACCOUNT_ID_OR_ROLE_ARN_MESSAGE]})
        if "role_arn" not in attrs and "account_id" not in attrs:
            raise ValidationError({"account_id": [AWS_ACCOUNT_ID_MESSAGE]})
        return attrs


class AwsVerificationInput(TypedDict):
    verification_receipt: str


class AwsVerificationInputSerializer(CamelSnakeSerializer[AwsVerificationInput]):
    verification_receipt = CharField(max_length=2048)
