from typing import Any

from django.db.models import Q
from django.utils.translation import gettext_lazy as _
from rest_framework import serializers
from rest_framework.fields import empty

from sentry.auth.email import ascii_casefold
from sentry.users.models.user import User
from sentry.web.forms import fields

EMAIL_ALREADY_REGISTERED = _("An account is already registered with that email address.")


class AllowedEmailField(serializers.EmailField):
    """Validate email syntax and reject disallowed addresses.

    Set `for_registration=True` when the address will become a new account's
    login. The field then:

    - Rejects case-insensitive matches against existing logins, including
      non-ASCII matches such as "ı" and "i", to block look-alike logins.
    - Lowercases only ASCII A-Z in the returned address. Python's `.lower()`
      can turn some non-ASCII letters into ASCII and save the address as
      someone else's.

    Registration still needs to handle uniqueness errors when saving the account.
    """

    type_name = "AllowedEmailField"
    type_label = "email"
    form_field_class = fields.AllowedEmailField

    default_error_messages = {"invalid": _("Enter a valid email address.")}
    default_validators = fields.AllowedEmailField.default_validators

    def __init__(self, *, for_registration: bool = False, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.for_registration = for_registration

    def run_validation(self, data: object = empty) -> str | None:
        email: str | None = super().run_validation(data)
        if not self.for_registration or not email:
            return email

        if User.objects.filter(
            Q(username__iexact=email) | Q(email__iexact=email) | Q(email_unique__iexact=email)
        ).exists():
            raise serializers.ValidationError(EMAIL_ALREADY_REGISTERED)

        return ascii_casefold(email)
