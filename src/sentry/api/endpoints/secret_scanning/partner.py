import logging
from typing import override

import sentry_sdk
from django.core.exceptions import RequestDataTooBig
from django.db import DatabaseError
from django.http import HttpResponse
from django.http.request import HttpRequest
from django.http.response import HttpResponseBase
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_exempt
from django.views.generic.base import View
from sentry_sdk.types import Event, Hint

from sentry import options, ratelimits
from sentry.security.secret_scanning.findings import (
    InvalidPayload,
    TooManyFindings,
    parse_findings,
    save_findings,
)
from sentry.security.secret_scanning.partners import PARTNERS, PartnerConfig
from sentry.security.secret_scanning.signatures import (
    KeysUnavailable,
    SignatureVerificationError,
    verify_partner_signature,
)
from sentry.security.secret_scanning.tasks import queue_findings
from sentry.utils import metrics
from sentry.web.frontend.base import control_silo_view

logger = logging.getLogger(__name__)

MAX_BODY_BYTES = 1024 * 1024


@control_silo_view
class SecretScanningPartnerEndpoint(View):
    """
    Receives exposed Sentry tokens from a secret-scanning partner. The partner's
    signature is the only authorization. Tokens are hashed on arrival, and
    revoked by a task.
    """

    @override
    @method_decorator(csrf_exempt)
    def dispatch(self, request: HttpRequest, *args: object, **kwargs: str) -> HttpResponseBase:
        if request.method != "POST":
            return HttpResponse(status=405)
        # The body and the frames' local variables hold plaintext tokens, so keep
        # both out of any event sent while handling the request.
        sentry_sdk.get_current_scope().add_event_processor(_scrub_event)

        config = PARTNERS.get(kwargs.get("partner", ""))
        response = self._handle(request, config) if config else HttpResponse(status=404)
        metrics.incr(
            "secret_scanning.partner.requests",
            tags={"partner": config.slug if config else "unknown", "status": response.status_code},
            skip_internal=False,
        )
        return response

    def _handle(self, request: HttpRequest, config: PartnerConfig) -> HttpResponseBase:
        if "HTTP_AUTHORIZATION" in request.META:
            return HttpResponse(status=403)
        if not options.get(config.enabled_option):
            return HttpResponse(status=503)
        try:
            if int(request.META.get("CONTENT_LENGTH") or 0) > MAX_BODY_BYTES:
                return HttpResponse(status=413)
            payload = request.body
            if len(payload) > MAX_BODY_BYTES:
                return HttpResponse(status=413)
        except ValueError:
            return HttpResponse(status=400)
        except RequestDataTooBig:
            return HttpResponse(status=413)

        key_id = request.headers.get(f"{config.header_prefix}-Public-Key-Identifier", "")
        signature = request.headers.get(f"{config.header_prefix}-Public-Key-Signature", "")
        try:
            verify_partner_signature(payload, signature, key_id, config.keys_url)
        except SignatureVerificationError:
            return HttpResponse(status=401)
        except KeysUnavailable:
            return HttpResponse(status=503)

        # Counted after verification, so unsigned requests can't use up the budget.
        if ratelimits.backend.is_limited(
            "secret-scanning:partners",
            limit=options.get("secret-scanning.partners.requests-per-minute"),
            window=60,
        ):
            return HttpResponse(status=503)

        try:
            findings = parse_findings(payload)
        except TooManyFindings:
            return HttpResponse(status=413)
        except InvalidPayload:
            return HttpResponse(status=400)

        try:
            finding_ids = save_findings(config.slug, findings)
        except DatabaseError:
            logger.warning(
                "secret_scanning.partner.save-failure",
                extra={"partner": config.slug},
                exc_info=True,
            )
            return HttpResponse(status=503)

        if finding_ids:
            try:
                queue_findings(finding_ids)
            except Exception:
                # The findings are saved, so the sweeper processes them later.
                logger.warning(
                    "secret_scanning.partner.enqueue-failure",
                    extra={"partner": config.slug},
                    exc_info=True,
                )

        return HttpResponse(status=202)


def _scrub_event(event: Event, hint: Hint) -> Event:
    request = event.get("request")
    if request is not None:
        request.pop("data", None)
    for interface in (event.get("exception"), event.get("threads")):
        for value in (interface or {}).get("values") or []:
            for frame in (value.get("stacktrace") or {}).get("frames") or []:
                frame.pop("vars", None)
    return event
