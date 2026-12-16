from typing import TypedDict

from rest_framework.exceptions import ValidationError
from rest_framework.fields import CharField, ChoiceField

from sentry.api.serializers.rest_framework.base import CamelSnakeSerializer
from sentry.integrations.aws.client import (
    AWS_ACCOUNT_ID_MESSAGE,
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


class AwsSetupRoleInput(TypedDict):
    account_id: str
    region: str


class AwsSetupRoleSerializer(CamelSnakeSerializer[AwsSetupRoleInput]):
    """Setup takes the AWS account ID, from which Sentry derives the role ARN."""

    account_id = CharField(max_length=12, error_messages={"required": AWS_ACCOUNT_ID_MESSAGE})
    region = ChoiceField(choices=AWS_MCP_REGIONS)

    def validate_account_id(self, value: str) -> str:
        # CharField trims surrounding whitespace before this runs.
        if not AWS_ACCOUNT_ID_RE.fullmatch(value):
            raise ValidationError(AWS_ACCOUNT_ID_MESSAGE)
        return value


class AwsVerificationInput(TypedDict):
    verification_receipt: str


class AwsVerificationInputSerializer(CamelSnakeSerializer[AwsVerificationInput]):
    verification_receipt = CharField(max_length=2048)
