import logging

from django.conf import settings
from django.db import router, transaction
from rest_framework.request import Request
from rest_framework.response import Response

import sentry
from sentry import options
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import Endpoint, all_silo_endpoint
from sentry.api.permissions import SuperuserPermission
from sentry.auth.principal import acting_user_id
from sentry.options.store import Key
from sentry.utils.email import is_smtp_enabled

logger = logging.getLogger("sentry")

SYSTEM_OPTIONS_ALLOWLIST = frozenset(
    [
        # Used during setup before the superadmin role with the options.admin permission is authed
        "system.admin-email"
    ]
)
MAIL_TLS_SSL_OPTIONS = ("mail.use-tls", "mail.use-ssl")


def _is_secret(k: Key) -> bool:
    keywords = ["secret", "private", "token"]
    return ((k.flags & options.FLAG_CREDENTIAL) != 0) or any(
        [keyword in k.name for keyword in keywords]
    )


@all_silo_endpoint
class SystemOptionsEndpoint(Endpoint):
    publish_status = {
        "GET": ApiPublishStatus.PRIVATE,
        "PUT": ApiPublishStatus.PRIVATE,
    }
    owner = ApiOwner.HYBRID_CLOUD
    permission_classes = (SuperuserPermission,)

    def get(self, request: Request) -> Response:
        query = request.GET.get("query")
        required_only = query == "is:required"
        if query == "is:required":
            option_list = options.filter(flag=options.FLAG_REQUIRED)
        elif query:
            return Response(f"{query} is not a supported search query", status=400)
        else:
            option_list = options.all()

        smtp_disabled = not is_smtp_enabled()
        disable_mail_tls_ssl_pair = required_only and self.__should_disable_mail_tls_ssl_pair()

        results = {}
        for k in option_list:
            disabled, disabled_reason = False, None

            if k.name in MAIL_TLS_SSL_OPTIONS and disable_mail_tls_ssl_pair:
                disabled_reason, disabled = "diskPriority", True
            elif (
                smtp_disabled
                and k.name[:5] == "mail."
                and not (required_only and k.name in MAIL_TLS_SSL_OPTIONS)
            ):
                disabled_reason, disabled = "smtpDisabled", True
            elif bool(
                k.flags & options.FLAG_PRIORITIZE_DISK and settings.SENTRY_OPTIONS.get(k.name)
            ):
                # TODO(mattrobenolt): Expose this as a property on Key.
                disabled_reason, disabled = "diskPriority", True

            # TODO(mattrobenolt): help, placeholder, title, type
            results[k.name] = {
                "value": options.get(k.name) if not _is_secret(k) else "[redacted]",
                "field": {
                    "default": k.default(),
                    "required": bool(k.flags & options.FLAG_REQUIRED),
                    "disabled": disabled,
                    "disabledReason": disabled_reason,
                    "isSet": options.isset(k.name),
                    "allowEmpty": bool(k.flags & options.FLAG_ALLOW_EMPTY),
                },
            }

        return Response(results)

    def __should_disable_mail_tls_ssl_pair(self) -> bool:
        for option_name in MAIL_TLS_SSL_OPTIONS:
            if not options.is_set_on_disk(option_name):
                continue

            if settings.SENTRY_OPTIONS[option_name] != options.lookup_key(option_name).default():
                return True

        return False

    def has_permission(self, request: Request) -> bool:
        if settings.SENTRY_SELF_HOSTED and request.user.is_superuser:
            return True
        if not request.access.has_permission("options.admin"):
            # We ignore options.admin permission if all keys in the update match the allowlist.
            return bool(request.data) and all(
                [k in SYSTEM_OPTIONS_ALLOWLIST for k in request.data.keys()]
            )

        return True

    def put(self, request: Request) -> Response:
        if not self.has_permission(request):
            return Response(status=403)

        # TODO(dcramer): this should validate options before saving them
        for k, v in request.data.items():
            if v and isinstance(v, str):
                v = v.strip()
            try:
                option = options.lookup_key(k)
            except options.UnknownOption:
                # TODO(dcramer): unify API errors
                return Response(
                    {"error": "unknown_option", "errorDetail": {"option": k}}, status=400
                )

            try:
                # Reject externally managed SaaS configuration before opening
                # an option-store transaction, including empty-value deletes.
                if options.is_saas_runtime_option(k):
                    raise AssertionError("%r cannot be changed at runtime" % k)
                with transaction.atomic(router.db_for_write(options.default_store.model)):
                    if not (option.flags & options.FLAG_ALLOW_EMPTY) and not v:
                        options.delete(k)
                    else:
                        options.set(k, v, channel=options.UpdateChannel.APPLICATION)

                    logger.info(
                        "options.update",
                        extra={
                            "ip_address": request.META["REMOTE_ADDR"],
                            "user_id": acting_user_id(request.user),
                            "option_key": k,
                            "option_value": "[redacted]" if _is_secret(option) else v,
                        },
                    )
            except (TypeError, AssertionError) as e:
                # TODO(chadwhitacre): Use a custom exception for the
                # immutability case, especially since asserts disappear with
                # `python -O`.
                return Response(
                    {
                        "error": "invalid_type" if type(e) is TypeError else "immutable_option",
                        "errorDetail": {"option": k, "message": str(e)},
                    },
                    status=400,
                )
        if settings.SENTRY_SELF_HOSTED:
            options.set(
                "sentry:version-configured",
                sentry.get_version(),
                channel=options.UpdateChannel.APPLICATION,
            )
        return Response(status=200)
