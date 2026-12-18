from typing import Any, NotRequired, TypedDict

from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from sentry import newsletter
from sentry.auth import password_validation
from sentry.users.api.parsers.email import AllowedEmailField
from sentry.users.models.user import User
from sentry.utils.dates import get_timezone_choices

MISSING_PASSWORD_OR_U2F_CODE = "missing_password_or_u2f"


class RegistrationRequest(TypedDict):
    email: str
    name: str
    password: str
    subscribe: NotRequired[bool]
    timezone: NotRequired[str]


class AuthVerifyRequest(TypedDict, total=False):
    password: str
    challenge: str
    response: str


class AuthVerifyValidator(serializers.Serializer[AuthVerifyRequest]):
    password = serializers.CharField(required=False, trim_whitespace=False)
    # For u2f
    challenge = serializers.CharField(required=False, trim_whitespace=False)
    response = serializers.CharField(required=False, trim_whitespace=False)

    def validate(self, data: AuthVerifyRequest) -> AuthVerifyRequest:
        if "password" in data:
            return data
        if "challenge" in data and "response" in data:
            return data
        raise serializers.ValidationError(
            detail="You must provide `password` or `challenge` and `response`.",
            code=MISSING_PASSWORD_OR_U2F_CODE,
        )


class RegistrationValidator(serializers.Serializer[RegistrationRequest]):
    email = AllowedEmailField(max_length=128, for_registration=True)
    name = serializers.CharField(max_length=200)
    password = serializers.CharField(trim_whitespace=False)
    subscribe = serializers.BooleanField(required=True)
    timezone = serializers.ChoiceField(
        choices=get_timezone_choices(), required=False, allow_blank=True
    )

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        if not newsletter.backend.is_enabled():
            self.fields.pop("subscribe")

    def validate(self, data: RegistrationRequest) -> RegistrationRequest:
        try:
            password_validation.validate_password(data["password"], user=User(email=data["email"]))
        except DjangoValidationError as error:
            raise serializers.ValidationError({"password": error.messages}) from error
        return data
