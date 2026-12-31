import base64
import hashlib
import logging
from typing import Any

import sentry_sdk
from django.conf import settings
from django.db.models import Q
from django.http import HttpResponse
from django.http.request import HttpRequest
from django.http.response import HttpResponseBase
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_exempt
from django.views.generic.base import View

from sentry import options
from sentry.integrations.github.constants import GITHUB_API_ACCEPT_HEADER
from sentry.models.apitoken import ApiToken
from sentry.models.orgauthtoken import OrgAuthToken
from sentry.organizations.absolute_url import generate_organization_url
from sentry.organizations.services.organization import organization_service
from sentry.security.exposed_tokens import ExposedToken
from sentry.security.models.exposedtokenpartnerfinding import ExposedTokenPartnerFinding
from sentry.security.secret_scanning.findings import (
    GITHUB_PARTNER,
    parse_github_findings,
    save_findings,
)
from sentry.security.secret_scanning.scrub import scrub_tokens_from_event
from sentry.security.secret_scanning.signatures import (
    KeysUnavailable,
    SignatureVerificationError,
    verify_partner_signature,
)
from sentry.security.secret_scanning.tasks import queue_findings
from sentry.service_accounts.models import ServiceAccountToken
from sentry.types.token import AuthTokenType
from sentry.users.models.user import User
from sentry.utils import json, metrics
from sentry.utils.email import MessageBuilder
from sentry.utils.http import absolute_uri
from sentry.web.frontend.base import control_silo_view

logger = logging.getLogger(__name__)

MAX_BODY_BYTES = 1024 * 1024
GITHUB_KEYS_URL = "https://api.github.com/meta/public_keys/secret_scanning"

TOKEN_TYPE_HUMAN_READABLE = {
    AuthTokenType.USER: "Personal Token",
    AuthTokenType.ORG: "Organization Token",
    AuthTokenType.SERVICE_ACCOUNT: "Service Account Token",
}

REVOKE_URLS = {
    AuthTokenType.USER: "/settings/account/api/auth-tokens/",
    AuthTokenType.ORG: "/settings/auth-tokens/",
    AuthTokenType.SERVICE_ACCOUNT: "/settings/service-accounts/",
}


def _github_keys_headers() -> dict[str, str]:
    """
    Headers for fetching GitHub's key list. The request authenticates as the
    GitHub login OAuth app when one is configured, for its higher rate limit.
    """
    headers = {"Accept": GITHUB_API_ACCEPT_HEADER}
    client_id = settings.SENTRY_GITHUB_LOGIN_CLIENT_ID
    client_secret = settings.GITHUB_API_SECRET
    if client_id and isinstance(client_secret, str) and client_secret:
        credentials = base64.b64encode(f"{client_id}:{client_secret}".encode()).decode()
        headers["Authorization"] = f"Basic {credentials}"
    return headers


def _alert_token_type(token_str: str) -> AuthTokenType | None:
    """
    The type a reported token's prefix names, or None for a type this endpoint
    does not handle. A token with no known prefix is read as a legacy personal
    token.
    """
    if token_str.startswith(AuthTokenType.ORG):
        return AuthTokenType.ORG
    if token_str.startswith(AuthTokenType.SERVICE_ACCOUNT):
        return AuthTokenType.SERVICE_ACCOUNT
    if token_str.startswith((AuthTokenType.USER_APP, AuthTokenType.INTEGRATION)):
        return None
    return AuthTokenType.USER


def _find_token(
    token_type: AuthTokenType, hashed_token: str
) -> ApiToken | OrgAuthToken | ServiceAccountToken | None:
    """
    The token GitHub reported, if it exists: a personal token in any state, an
    org or service account token only while it is still active.
    """
    if token_type == AuthTokenType.ORG:
        return OrgAuthToken.objects.get_or_none(token_hashed=hashed_token, date_deactivated=None)
    if token_type == AuthTokenType.SERVICE_ACCOUNT:
        # An OAuth token's refresh token uses the same format.
        return ServiceAccountToken.objects.get_or_none(
            Q(token_hashed=hashed_token) | Q(refresh_token_hashed=hashed_token),
            date_deactivated=None,
        )
    return ApiToken.objects.get_or_none(hashed_token=hashed_token)


@control_silo_view
class SecretScanningGitHubEndpoint(View):
    @method_decorator(csrf_exempt)
    def dispatch(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponseBase:
        if request.method != "POST":
            return HttpResponse(status=405)

        response = super().dispatch(request, *args, **kwargs)
        metrics.incr(
            "secret-scanning.github.webhooks",
            1,
            tags={"status": response.status_code},
            skip_internal=False,
        )
        return response

    def post(self, request: HttpRequest) -> HttpResponseBase:
        # The body and this frame's locals hold plaintext tokens, so keep both out
        # of any event sent while handling the request.
        sentry_sdk.get_current_scope().add_event_processor(scrub_tokens_from_event)

        if request.headers.get("Content-Type") != "application/json":
            return HttpResponse(
                json.dumps({"details": "invalid content type specified"}), status=400
            )

        verify = options.get("secret-scanning.github.enable-signature-verification")
        signature = request.headers.get("Github-Public-Key-Signature", "")
        key_id = request.headers.get("Github-Public-Key-Identifier", "")
        # A request without both signature headers is rejected before its body is read.
        if verify and not (signature and key_id):
            return HttpResponse(json.dumps({"details": "invalid signature"}), status=400)

        try:
            content_length = int(request.META.get("CONTENT_LENGTH") or 0)
        except ValueError:
            return HttpResponse(json.dumps({"details": "invalid content length"}), status=400)
        if content_length > MAX_BODY_BYTES or len(request.body) > MAX_BODY_BYTES:
            return HttpResponse(json.dumps({"details": "payload too large"}), status=413)
        payload = request.body

        if verify:
            try:
                # GitHub's key identifiers hash the PEM text, not the DER key.
                verify_partner_signature(
                    payload,
                    signature,
                    key_id,
                    GITHUB_KEYS_URL,
                    headers=_github_keys_headers(),
                    check_key_ids=False,
                )
            except SignatureVerificationError as e:
                sentry_sdk.capture_exception(e)
                return HttpResponse(json.dumps({"details": "invalid signature"}), status=400)
            except KeysUnavailable:
                # GitHub's keys could not be fetched or checked just now, so the
                # delivery is neither accepted nor refused.
                return HttpResponse(
                    json.dumps({"details": "signature keys unavailable"}), status=503
                )

        alerts = json.loads(payload)

        # Findings are saved before any email is skipped, so a token can't end up
        # with neither. They are queued only once the tokens are labelled, since
        # the pipeline may revoke a token as soon as its finding is queued.
        finding_ids: list[int] = []
        pending_hashes: set[str] = set()
        if options.get("secret-scanning.github.pipeline-enabled"):
            finding_ids, pending_hashes = self._save_findings(alerts)
        # A live pipeline revokes the tokens of its pending findings and sends
        # its own notice. In a dry run it only records them, so the endpoint
        # still emails for every token.
        if options.get("secret-scanning.github.dry-run"):
            pending_hashes = set()
        try:
            return self._label_alerts(alerts, pipeline_hashes=pending_hashes)
        finally:
            self._queue_findings(finding_ids)

    def _label_alerts(
        self, alerts: list[dict[str, Any]], *, pipeline_hashes: set[str]
    ) -> HttpResponse:
        response = []
        for alert in alerts:
            token_str = alert["token"]
            token_type = _alert_token_type(token_str)
            if token_type is None:
                # TODO: add support for other token types
                return HttpResponse(
                    json.dumps({"details": "auth token type is not implemented"}), status=501
                )

            hashed_token = hashlib.sha256(token_str.encode()).hexdigest()
            token = _find_token(token_type, hashed_token)
            if token is not None:
                if ExposedToken.recognize(token_str) is None:
                    # The pipeline won't take a token of this shape, so this
                    # counts how much the email below is still needed.
                    metrics.incr(
                        "secret-scanning.github.unrecognized-token",
                        tags={"token_type": token_type},
                        sample_rate=1.0,
                    )
                if hashed_token not in pipeline_hashes and not self._email_owners(
                    alert, token_type, token, hashed_token
                ):
                    continue

            response.append(
                {
                    "token_hash": hashed_token,
                    "token_type": alert["type"],
                    "label": "true_positive" if token is not None else "false_positive",
                }
            )

        return HttpResponse(json.dumps(response), status=200)

    def _save_findings(self, alerts: list[dict[str, Any]]) -> tuple[list[int], set[str]]:
        """
        Save the reported tokens this endpoint can label as pipeline findings.
        Returns the ids of the findings still pending and the hashes of their
        tokens, both empty when the findings could not be saved.
        """
        try:
            # The pipeline strips a token before reading it and this endpoint
            # does not, so a padded token stays out and both see the same tokens.
            labelled = [
                alert
                for alert in alerts
                if alert["token"] == alert["token"].strip()
                and _alert_token_type(alert["token"]) is not None
            ]
            finding_ids = save_findings(GITHUB_PARTNER, parse_github_findings(labelled))
            hashes = ExposedTokenPartnerFinding.objects.filter(id__in=finding_ids).values_list(
                "hashes", flat=True
            )
            return finding_ids, {h for finding_hashes in hashes for h in finding_hashes}
        except Exception:
            logger.exception("secret_scanning.github.save-failure")
            return [], set()

    def _queue_findings(self, finding_ids: list[int]) -> None:
        try:
            queue_findings(finding_ids)
        except Exception:
            # The sweeper picks up a finding that was saved but not queued.
            logger.warning("secret_scanning.github.enqueue-failure", exc_info=True)

    def _email_owners(
        self,
        alert: dict[str, Any],
        token_type: AuthTokenType,
        token: ApiToken | OrgAuthToken | ServiceAccountToken,
        hashed_token: str,
    ) -> bool:
        """
        Email the token's owners that it was exposed. False when the token's
        organization is gone, which the response then leaves out.
        """
        logger.info(
            "found an exposed auth token",
            extra={
                "exposed_source": alert["source"],
                "exposed_url": alert["url"],
                "token_type": token_type,
            },
        )

        url_prefix = options.get("system.url-prefix")
        if isinstance(token, ApiToken):
            # for personal token, send an alert to the token owner
            users = User.objects.filter(id=token.user_id)
        else:
            # for org and service account tokens, alert all organization owners
            organization = organization_service.get(id=token.organization_id)
            if organization is None:
                return False

            owner_members = organization_service.get_organization_owner_members(
                organization_id=organization.id
            )
            users = User.objects.filter(id__in=[om.user_id for om in owner_members])
            url_prefix = generate_organization_url(organization.slug)

        token_type_human_readable = TOKEN_TYPE_HUMAN_READABLE.get(token_type, "Auth Token")
        context = {
            "datetime": timezone.now(),
            "token_name": token.name,
            "token_type": token_type_human_readable,
            "token_redacted": f"{token_type}...{token.token_last_characters}",
            "hashed_token": hashed_token,
            "exposed_source": alert["source"],
            "exposed_url": alert["url"],
            "revoke_url": absolute_uri(REVOKE_URLS.get(token_type, "/"), url_prefix=url_prefix),
        }

        subject = f"Action Required: {token_type_human_readable} Exposed"
        msg = MessageBuilder(
            subject=f"{settings.EMAIL_SUBJECT_PREFIX}{subject}",
            template="sentry/emails/secret-scanning/body.txt",
            html_template="sentry/emails/secret-scanning/body.html",
            type="user.secret-scanning-alert",
            context=context,
        )
        msg.send_async([u.email for u in users])
        return True
