from django.http import HttpRequest, HttpResponse, HttpResponseBase
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from django.views.generic import View

from sentry import options
from sentry.agent_handoff.codes import HANDOFF_CODE_PATTERN
from sentry.agent_handoff.runbook import render_claim_runbook
from sentry.web.decorators import ai_machine_readable
from sentry.web.frontend.base import control_silo_view


@control_silo_view
@ai_machine_readable
class AgentHandoffView(View):
    http_method_names = ["get", "head", "options"]

    @method_decorator(never_cache)
    def dispatch(self, request: HttpRequest, *args: object, **kwargs: object) -> HttpResponseBase:
        response = super().dispatch(request, *args, **kwargs)
        response["Referrer-Policy"] = "no-referrer"
        response["X-Robots-Tag"] = "noindex, nofollow, noarchive"
        response["X-Content-Type-Options"] = "nosniff"
        return response

    def get(self, request: HttpRequest) -> HttpResponse:
        # The code is written into shell commands, so only a well-formed one is used. Any
        # other value falls back to the guide that asks the agent for the code.
        code = request.GET.get("code", "")
        return HttpResponse(
            render_claim_runbook(
                sentry_url=options.get("system.url-prefix"),
                handoff_code=code if HANDOFF_CODE_PATTERN.fullmatch(code) else None,
            ),
            content_type="text/markdown; charset=utf-8",
        )
