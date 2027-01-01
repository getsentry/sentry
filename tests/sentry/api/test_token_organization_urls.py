import re
from collections.abc import Iterable, Iterator

from django.conf import settings
from django.urls import Resolver404, URLPattern, URLResolver, get_resolver, resolve
from django.utils.regex_helper import normalize

from sentry.api.base import Endpoint
from sentry.api.exceptions import UserRequired
from sentry.models.apitoken import ApiToken
from sentry.models.apitokenorganization import ApiTokenOrganization
from sentry.testutils.cases import APITestCase
from sentry.testutils.silo import no_silo_test

HTTP_METHODS = ("get", "post", "put", "patch", "delete")
ORGANIZATION_PARAMS = {"organization_id_or_slug", "organization_slug", "organization_id"}

# Endpoints with an organization in their URL that never check the caller's access to it, or
# that refuse the token for another reason first.
NOT_LIMITED_BY_TOKEN = {
    # Anyone can call these. They return or change nothing that needs access to the organization.
    "AuthDemoLoginEndpoint",
    "AuthOrganizationConfigEndpoint",
    "OrganizationJoinRequestEndpoint",
    # The URL holds the secret: an invite, a share link, or a download link.
    "AcceptOrganizationInvite",
    "ProjectInstallablePreprodArtifactDownloadEndpoint",
    "SharedGroupDetailsEndpoint",
    # The request carries its own signature or credential, and the token is ignored.
    "BitbucketServerWebhookEndpoint",
    "BitbucketWebhookEndpoint",
    "CursorWebhookEndpoint",
    "ObjectstoreEndpoint",
    "OrganizationFlagsHooksEndpoint",
    "OrganizationUnsubscribeIssue",
    "OrganizationUnsubscribeProject",
    # Only for staff.
    "OrganizationForkEndpoint",
    "PreprodSnapshotRecompareEndpoint",
    "ProjectPreprodArtifactDownloadEndpoint",
    # Only for the organization's identity provider.
    "OrganizationSCIMTeamDetails",
    # Personal tokens are refused in every organization.
    "OrganizationAuthTokenDetailsEndpoint",
    "OrganizationAuthTokensEndpoint",
}


def get_organization_endpoints(
    patterns: Iterable[URLPattern | URLResolver], prefix: str = ""
) -> Iterator[tuple[str, type[Endpoint]]]:
    """The URL regex and class of each endpoint with an organization in its URL."""
    for pattern in patterns:
        regex = prefix + pattern.pattern.regex.pattern
        if isinstance(pattern, URLResolver):
            yield from get_organization_endpoints(pattern.url_patterns, regex)
            continue
        view_class = getattr(pattern.callback, "view_class", None)
        if (
            view_class is not None
            and issubclass(view_class, Endpoint)
            and ORGANIZATION_PARAMS & set(re.findall(r"\(\?P<(\w+)>", regex))
        ):
            yield regex, view_class


def build_url(regex: str, view_class: type[Endpoint], params: dict[str, str]) -> str:
    """A URL that reaches the endpoint, with a placeholder for each param not in `params`."""
    # normalize() can't expand alternatives, so keep the first of each.
    regex = re.sub(r"\(\?:(\w[\w-]*)\|[^()]*\)", r"\1", regex)
    for placeholder in ("1", "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa", "a" * 32, "latest"):
        for template, names in normalize(regex):
            url = "/" + template % {name: params.get(name, placeholder) for name in names}
            try:
                if resolve(url).func.view_class is view_class:  # type: ignore[attr-defined]
                    return url
            except (AttributeError, Resolver404):
                continue
    raise AssertionError(
        f"No placeholder fits the URL of {view_class.__name__}: {regex}. Add one to build_url."
    )


@no_silo_test
class TokenOrganizationUrlsTest(APITestCase):
    def test_limited_token_is_refused(self) -> None:
        user = self.create_user()
        granted = self.create_organization(owner=user)
        other = self.create_organization(owner=user)
        team = self.create_team(organization=other, members=[user])
        project = self.create_project(organization=other, teams=[team])
        group = self.create_group(project=project)
        environment = self.create_environment(organization=other, project=project)
        monitor = self.create_monitor(organization=other, project=project)
        self.create_monitor_environment(monitor=monitor, environment_id=environment.id)
        params = {
            **dict.fromkeys(ORGANIZATION_PARAMS, other.slug),
            "project_id_or_slug": project.slug,
            "team_id_or_slug": str(team.id),
            "issue_id": str(group.id),
            "short_id": str(group.qualified_short_id),
            "monitor_id_or_slug": monitor.slug,
            "environment": environment.name,
        }
        # Every scope, so that a missing one isn't what refuses the token.
        token = ApiToken.objects.create(
            user=user, scope_list=sorted(settings.SENTRY_SCOPES), all_organizations=False
        )
        ApiTokenOrganization.objects.create(api_token=token, organization_id=granted.id)

        not_limited = set()
        for regex, view_class in get_organization_endpoints(get_resolver().url_patterns):
            url = build_url(regex, view_class, params)
            for method in HTTP_METHODS:
                if hasattr(view_class, method) and not self.is_refused(token, method, url):
                    not_limited.add(view_class.__name__)

        assert not_limited == NOT_LIMITED_BY_TOKEN, (
            "A token limited to other organizations must not reach an endpoint with an "
            "organization in its URL. Use a permission class that calls determine_access, such "
            "as OrganizationPermission. If the endpoint is meant to skip that check, add it to "
            "NOT_LIMITED_BY_TOKEN."
        )

    def is_refused(self, token: ApiToken, method: str, url: str) -> bool:
        response = self.client.generic(
            method.upper(),
            url,
            data="{}",
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {token.token}",
        )
        if response.get("WWW-Authenticate") == 'Bearer error="token_organization_required"':
            return True
        data = getattr(response, "data", None)
        detail = data.get("detail") if isinstance(data, dict) else None
        # The endpoint refuses personal tokens, but takes a browser session.
        if isinstance(detail, dict) and detail.get("code") == UserRequired.code:
            return True
        # The endpoint doesn't take tokens at all.
        return getattr(detail, "code", None) == "not_authenticated"
