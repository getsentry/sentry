from django.conf import settings
from django.utils.deprecation import MiddlewareMixin
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.utils import json

TRUSTED_TYPES_HEADER = "Content-Security-Policy-Report-Only"


class SecurityHeadersMiddleware(MiddlewareMixin):
    """
    Ensure that we have proper security headers set.
    """

    def process_response(self, request: Request, response: Response) -> Response:
        if not request.path.startswith("/extensions/jira/"):
            response.setdefault("X-Frame-Options", "deny")
        response.setdefault("X-Content-Type-Options", "nosniff")
        response.setdefault("X-XSS-Protection", "1; mode=block")

        self.add_trusted_types_header(response)
        self.add_reporting_endpoints_header(response)

        report_to_groups = []

        # Add COOP and Report-To headers if COOP_ENABLED
        if getattr(settings, "COOP_ENABLED", False):
            coop_report_to = getattr(settings, "COOP_REPORT_TO", None)

            coop_value = "same-origin"
            if coop_report_to:
                coop_value += '; report-to="coop-endpoint"'

            coop_header = "Cross-Origin-Opener-Policy-Report-Only"
            if not getattr(settings, "COOP_REPORT_ONLY", True):
                coop_header = "Cross-Origin-Opener-Policy"

            response[coop_header] = coop_value

            if coop_report_to:
                report_to_groups.append(
                    {
                        "group": "coop-endpoint",
                        "max_age": 86400,
                        "endpoints": [{"url": coop_report_to}],
                    }
                )

        nel_report_to = getattr(settings, "NEL_REPORT_TO", None)
        if (
            nel_report_to
            and response.status_code < 400
            and response.get("Content-Type", "").startswith("text/html")
            and not request.path.startswith(("/api/", "/js-sdk-loader/"))
        ):
            response["NEL"] = json.dumps(
                {
                    "report_to": "nel-endpoint",
                    "max_age": 86400,
                    "success_fraction": settings.NEL_SUCCESS_FRACTION,
                    "failure_fraction": settings.NEL_FAILURE_FRACTION,
                }
            )
            report_to_groups.append(
                {
                    "group": "nel-endpoint",
                    "max_age": 86400,
                    "endpoints": [{"url": nel_report_to}],
                }
            )

        if report_to_groups:
            response["Report-To"] = ", ".join(json.dumps(group) for group in report_to_groups)

        return response

    def add_trusted_types_header(self, response: Response) -> None:
        if not getattr(settings, "TRUSTED_TYPES_ENABLED", False):
            return

        if getattr(settings, "CSP_REPORT_ONLY", False):
            return

        directives = ["require-trusted-types-for 'script'"]

        policies = getattr(settings, "TRUSTED_TYPES_POLICIES", [])
        if policies:
            directives.append("trusted-types " + " ".join(policies))

        report_uri = getattr(settings, "TRUSTED_TYPES_REPORT_URI", None)
        if report_uri:
            directives.append(f"report-uri {report_uri}")

        response[TRUSTED_TYPES_HEADER] = "; ".join(directives)

    def add_reporting_endpoints_header(self, response: Response) -> None:
        endpoints = getattr(settings, "REPORTING_ENDPOINTS", None)
        if not endpoints:
            return

        response["Reporting-Endpoints"] = ", ".join(
            f'{name}="{url}"' for name, url in endpoints.items()
        )
