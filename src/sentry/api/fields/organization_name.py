import logging
from typing import Any
from urllib.parse import unquote

from rest_framework import serializers

from sentry.models.organization import ORGANIZATION_NAME_MAX_LENGTH
from sentry.utils.display_name_filter import is_spam_display_name
from sentry.utils.markup import contains_markup_or_url

logger = logging.getLogger("sentry.security")


class OrganizationNameField(serializers.CharField):
    def __init__(self, **kwargs: Any) -> None:
        super().__init__(max_length=ORGANIZATION_NAME_MAX_LENGTH, **kwargs)

    def _log_name_blocked(self, name: str, reason: str) -> None:
        extra: dict[str, object] = {"attempted_name": name, "reason": reason}
        request = self.context.get("request")
        if request is not None:
            extra["user_id"] = getattr(request.user, "id", None)
            extra["user_ip"] = request.META.get("REMOTE_ADDR")
            extra["user_agent"] = request.META.get("HTTP_USER_AGENT")
        org = self.context.get("organization")
        if org is not None:
            extra["org_id"] = org.id
            extra["org_slug"] = org.slug
        logger.warning("spam.display-name-blocked", extra=extra)

    def run_validators(self, value: str) -> None:
        super().run_validators(value)

        if "://" in value:
            self._log_name_blocked(value, "url_scheme")
            raise serializers.ValidationError(
                "Organization name cannot contain URL schemes (e.g. http:// or https://)."
            )

        if contains_markup_or_url(unquote(value)):
            self._log_name_blocked(value, "markup_or_url")
            raise serializers.ValidationError("Organization name cannot contain a URL or HTML.")

        if is_spam_display_name(value):
            self._log_name_blocked(value, "spam_filter")
            raise serializers.ValidationError(
                "This name contains disallowed content. Please choose a different name."
            )
