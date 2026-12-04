from collections.abc import Mapping
from typing import Any

from rest_framework import serializers

from sentry.auth import password_validation
from sentry.users.models.user import User


class UserPasswordField(serializers.CharField):
    """Read a password exactly as entered and optionally enforce password policy."""

    def __init__(
        self,
        *,
        user_from_field: str | None = None,
        user_from_context: str | None = None,
        **kwargs: Any,
    ) -> None:
        if user_from_field is not None and user_from_context is not None:
            raise ValueError("Specify at most one password user source.")

        super().__init__(trim_whitespace=False, write_only=True, **kwargs)
        self.user_from_field = user_from_field
        self.user_from_context = user_from_context

    def run_validators(self, value: str) -> None:
        super().run_validators(value)
        if self.user_from_field is None and self.user_from_context is None:
            return

        user: User | None
        if self.user_from_context is not None:
            user = self.context[self.user_from_context]
        else:
            # Sibling fields may not have been validated when DRF reaches this field.
            data = getattr(self.parent, "initial_data", None)
            email = data.get(self.user_from_field) if isinstance(data, Mapping) else None
            user = User(email=email.strip()) if isinstance(email, str) and email.strip() else None

        password_validation.validate_password(value, user=user)
