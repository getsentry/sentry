from __future__ import annotations

from django.db import router, transaction
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework.request import Request
from rest_framework.response import Response

from sentry import options
from sentry.agent_signup import pow
from sentry.agent_signup.sdk_setup import sdk_setup
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import Endpoint, all_silo_endpoint
from sentry.auth.services.auth import AuthenticatedToken
from sentry.models.agentregistration import AgentRegistration, AgentRegistrationStatus
from sentry.models.group import Group
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.models.projectkey import ProjectKey
from sentry.models.team import Team, TeamStatus
from sentry.ratelimits.config import RateLimitConfig
from sentry.signals import project_created
from sentry.types.ratelimit import RateLimit, RateLimitCategory

SANDBOX_KEY_WINDOW = 60 * 60 * 24
RECENT_ISSUE_LIMIT = 5


def _sandbox_dsn(request: Request, key: ProjectKey) -> str:
    # POC shortcut: the DSN host follows the host the agent used (validated by
    # ALLOWED_HOSTS), so a local agent on a forwarded port can send events.
    # Production would return key.dsn_public.
    scheme = "https" if request.is_secure() else "http"
    return f"{scheme}://{key.public_key}@{request.get_host()}/{key.project_id}"


def _disabled() -> Response:
    return Response({"detail": "Anonymous agent signup is not enabled."}, status=404)


@all_silo_endpoint
@method_decorator(never_cache, name="dispatch")
class AgentChallengeEndpoint(Endpoint):
    """Issue a proof-of-work challenge for anonymous agent registration."""

    owner = ApiOwner.VALUE_DISCOVERY
    publish_status = {"POST": ApiPublishStatus.PRIVATE}
    authentication_classes = ()
    permission_classes = ()
    enforce_rate_limit = True
    rate_limits = RateLimitConfig(
        limit_overrides={"POST": {RateLimitCategory.IP: RateLimit(limit=20, window=60)}}
    )

    def post(self, request: Request) -> Response:
        if not options.get("agent-signup.enabled"):
            return _disabled()
        challenge = pow.issue_challenge(request.META.get("REMOTE_ADDR"))
        return Response(
            {
                "challenge": challenge.token,
                "algorithm": pow.ALGORITHM,
                "iterations": challenge.iterations,
                "segments": challenge.segments,
                "expires_at": challenge.expires_at.isoformat(),
            }
        )


# POC shortcut: all-silo so the monolith devserver serves it. A cell-silo
# endpoint without an org in the path would need routing work for production.
@all_silo_endpoint
@method_decorator(never_cache, name="dispatch")
class AgentSandboxEndpoint(Endpoint):
    """Create the registration's single project and return its DSN."""

    owner = ApiOwner.VALUE_DISCOVERY
    publish_status = {"GET": ApiPublishStatus.PRIVATE, "POST": ApiPublishStatus.PRIVATE}
    permission_classes = ()
    enforce_rate_limit = True
    rate_limits = RateLimitConfig(
        limit_overrides={
            "GET": {RateLimitCategory.USER: RateLimit(limit=30, window=60)},
            "POST": {RateLimitCategory.USER: RateLimit(limit=10, window=60)},
        }
    )

    def _registration(self, request: Request) -> AgentRegistration | Response:
        if not options.get("agent-signup.enabled"):
            return _disabled()
        token = request.auth
        if (
            not isinstance(token, AuthenticatedToken)
            or token.kind != "api_token"
            or token.organization_id is None
            or token.user_id is None
        ):
            return Response({"detail": "A pre-claim agent token is required."}, status=401)
        registration = AgentRegistration.objects.get_or_none(
            placeholder_user_id=token.user_id,
            organization_id=token.organization_id,
            status=AgentRegistrationStatus.PENDING,
        )
        if registration is None or registration.is_expired():
            return Response({"detail": "A pre-claim agent token is required."}, status=403)
        return registration

    def _sandbox_body(
        self, request: Request, project: Project, key: ProjectKey
    ) -> dict[str, object]:
        dsn = _sandbox_dsn(request, key)
        return {
            "organization": project.organization.slug,
            "project": project.slug,
            "projectId": str(project.id),
            "platform": project.platform,
            "dsn": dsn,
            "rateLimit": {"count": key.rate_limit_count, "window": key.rate_limit_window},
            "setup": sdk_setup(project.platform, dsn),
        }

    def get(self, request: Request) -> Response:
        """Report whether events have arrived, with the most recent issues."""
        registration = self._registration(request)
        if isinstance(registration, Response):
            return registration
        if registration.organization_id is None:
            return Response({"detail": "A pre-claim agent token is required."}, status=403)
        project = (
            Project.objects.filter(organization_id=registration.organization_id)
            .select_related("organization")
            .order_by("id")
            .first()
        )
        key = ProjectKey.objects.filter(project=project).order_by("id").first() if project else None
        if project is None or key is None:
            return Response({"detail": "No project yet. Create it with POST first."}, status=404)
        issues = list(
            Group.objects.filter(project=project).order_by("-last_seen")[:RECENT_ISSUE_LIMIT]
        )
        first_event_at = project.first_event or (
            min(issue.first_seen for issue in issues) if issues else None
        )
        return Response(
            {
                **self._sandbox_body(request, project, key),
                "firstEventReceived": first_event_at is not None,
                "firstEventAt": first_event_at.isoformat() if first_event_at else None,
                "recentIssues": [
                    {
                        "id": str(issue.id),
                        "shortId": issue.qualified_short_id,
                        "title": issue.title,
                        "count": issue.times_seen,
                        "firstSeen": issue.first_seen.isoformat(),
                        "lastSeen": issue.last_seen.isoformat(),
                    }
                    for issue in issues
                ],
            }
        )

    def post(self, request: Request) -> Response:
        registration = self._registration(request)
        if isinstance(registration, Response):
            return registration
        token = request.auth
        assert isinstance(token, AuthenticatedToken)

        platform = request.data.get("platform") or "other"
        if not isinstance(platform, str) or not Project.is_valid_platform(platform):
            return Response({"detail": "Invalid platform."}, status=400)

        organization = Organization.objects.get_from_cache(id=registration.organization_id)
        project = Project.objects.filter(organization=organization).order_by("id").first()
        created = False
        if project is None:
            with transaction.atomic(router.db_for_write(Project)):
                project = Project.objects.create(
                    organization=organization, name="agent-sandbox", platform=platform
                )
                team = (
                    Team.objects.filter(organization=organization, status=TeamStatus.ACTIVE)
                    .order_by("date_added")
                    .first()
                )
                if team:
                    project.add_team(team)
            project_created.send_robust(
                project=project, default_rules=False, sender=type(self), user_id=token.user_id
            )
            created = True

        key = ProjectKey.objects.filter(project=project).order_by("id").first()
        if key is None:
            key = ProjectKey.objects.create(project=project)
        limit = options.get("agent-signup.sandbox-event-limit")
        if key.rate_limit_count != limit or key.rate_limit_window != SANDBOX_KEY_WINDOW:
            key.update(rate_limit_count=limit, rate_limit_window=SANDBOX_KEY_WINDOW)

        return Response(self._sandbox_body(request, project, key), status=201 if created else 200)
