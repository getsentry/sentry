from __future__ import annotations

from itertools import islice
from typing import Literal, TypedDict

from django.http import HttpRequest
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.authentication import SessionNoAuthTokenAuthentication
from sentry.api.base import Endpoint, control_silo_endpoint
from sentry.apidocs.response_types import DetailResponse
from sentry.auth.principal import acting_user_id, is_acting_user
from sentry.constants import ObjectStatus
from sentry.integrations.github.install_session import (
    InstallSession,
    InstallSessionStatus,
    InstallSessionStep,
    get_connected_account,
    get_install_session,
)
from sentry.integrations.github.install_session_views import (
    CREATOR_LOST_PERMISSION,
    GENERIC_FAILURE,
    GITHUB_LOGIN_FAILURES,
    IMPERSONATING,
    NOT_ALLOWED,
    NOT_FOUND,
    USE_BROWSER,
    ApproverProblem,
    can_add_integrations,
    find_approver_problem,
    get_approver_context,
    get_problem_url,
    has_api_credentials,
    has_creator_permission,
    is_approver,
    is_available,
    is_impersonating,
    start_login,
)
from sentry.integrations.github.integration import GitHubIntegrationProvider
from sentry.integrations.models.organization_integration import OrganizationIntegration
from sentry.models.organization import OrganizationStatus
from sentry.models.organizationmapping import OrganizationMapping
from sentry.models.organizationmembermapping import OrganizationMemberMapping
from sentry.organizations.services.organization import RpcOrganization
from sentry.users.services.user.service import user_service
from sentry.utils.http import absolute_uri

MAX_CONNECTED_ORGANIZATIONS_SHOWN = 5


class PageOrganization(TypedDict):
    name: str
    slug: str


class PageCreator(TypedDict):
    name: str
    # None if it isn't verified: it could be anyone's.
    email: str | None


class RedirectPage(TypedDict):
    """The user has to go somewhere else first, such as to sign in."""

    stage: Literal["redirect"]
    redirectUrl: str


class ConfirmPage(TypedDict):
    stage: Literal["confirm"]
    githubAccount: str
    organization: PageOrganization
    userCode: str
    creator: PageCreator | None
    createdByAgent: bool
    connectedOrganizations: list[PageOrganization]


class ProgressPage(TypedDict):
    """
    Approved but not finished: the approver has to continue on GitHub, or Sentry is connecting the
    account, or it all happens in another browser.
    """

    stage: Literal["github", "linking", "elsewhere"]
    githubAccount: str
    organization: PageOrganization


class ResultPage(TypedDict):
    stage: Literal["result"]
    status: str
    detail: str | None
    githubAccount: str
    organization: PageOrganization
    isConnected: bool
    githubLogin: str | None


InstallSessionPage = RedirectPage | ConfirmPage | ProgressPage | ResultPage


def _get_connected_organizations(
    request: HttpRequest, session: InstallSession, *, user_id: int
) -> list[PageOrganization]:
    """
    Other Sentry organizations of the approver that the GitHub account is already connected to.

    A lookalike organization could ask them to connect an account their own organization uses, and
    with the app installed GitHub asks nothing more. The page comes before GitHub sign-in, and anyone
    can name any account, so it mustn't reveal where an account is used. Only organizations where
    the approver may add integrations count.
    """
    member_organization_ids = (
        OrganizationMemberMapping.objects.filter(user_id=user_id)
        .exclude(organization_id=session.organization_id)
        .values_list("organization_id", flat=True)
    )
    # Starts from the few organizations of one user. There is no index on integration names.
    connected_organization_ids = OrganizationIntegration.objects.filter(
        organization_id__in=list(member_organization_ids),
        status=ObjectStatus.ACTIVE,
        # A GitHub integration is named after the account it's installed on.
        integration__provider=GitHubIntegrationProvider.key,
        integration__name__iexact=session.github_org,
        integration__status=ObjectStatus.ACTIVE,
    ).values_list("organization_id", flat=True)
    organizations = OrganizationMapping.objects.filter(
        organization_id__in=list(connected_organization_ids),
        status=OrganizationStatus.ACTIVE,
    ).order_by("name", "organization_id")
    allowed = (org for org in organizations if can_add_integrations(request, org.organization_id))
    return [
        {"name": org.name, "slug": org.slug}
        for org in islice(allowed, MAX_CONNECTED_ORGANIZATIONS_SHOWN)
    ]


def _get_confirm_page(
    request: HttpRequest, session: InstallSession, organization: PageOrganization, *, user_id: int
) -> ConfirmPage:
    creator = user_service.get_user(user_id=session.creator_id)
    page_creator: PageCreator | None = None
    if creator is not None:
        page_creator = {
            "name": creator.get_display_name(),
            "email": creator.email if creator.has_verified_primary_email() else None,
        }
    return {
        "stage": "confirm",
        "githubAccount": session.github_org,
        "organization": organization,
        "userCode": session.user_code,
        "creator": page_creator,
        "createdByAgent": session.created_by_agent,
        "connectedOrganizations": _get_connected_organizations(request, session, user_id=user_id),
    }


def _get_result_page(
    request: Request, session: InstallSession, organization: PageOrganization
) -> ResultPage:
    detail = session.detail
    if detail is None and session.status is InstallSessionStatus.FAILED:
        detail = GENERIC_FAILURE

    github_account = session.github_org
    if session.status is InstallSessionStatus.COMPLETED:
        github_account = get_connected_account(session) or github_account

    # Other members don't need to know who the approver is on GitHub.
    show_login = session.detail in GITHUB_LOGIN_FAILURES and is_acting_user(
        request.user, session.approver_id
    )
    return {
        "stage": "result",
        "status": session.status.value,
        "detail": detail,
        "githubAccount": github_account,
        "organization": organization,
        # Set on a failure only if what failed came after linking.
        "isConnected": session.integration_id is not None,
        "githubLogin": session.github_login if show_login else None,
    }


def _respond(page: InstallSessionPage) -> Response[InstallSessionPage]:
    return Response(page)


def _redirect_to(path: str) -> Response[InstallSessionPage]:
    # Absolute, because the user may be on an organization's domain, where signing in would lead
    # to that organization instead.
    return _respond({"stage": "redirect", "redirectUrl": absolute_uri(path)})


def _refuse(detail: str, *, status: int) -> Response[DetailResponse]:
    return Response({"detail": detail}, status=status)


@control_silo_endpoint
@method_decorator(never_cache, name="dispatch")
class GithubInstallSessionPageEndpoint(Endpoint):
    owner = ApiOwner.CODING_WORKFLOWS
    publish_status = {"GET": ApiPublishStatus.PRIVATE}
    authentication_classes = (SessionNoAuthTokenAuthentication,)
    # Signed-out users are told where to sign in. Everyone else is checked against the session.
    permission_classes = ()

    def get(
        self, request: Request, session_id: str
    ) -> Response[InstallSessionPage] | Response[DetailResponse]:
        """
        Describe a GitHub install session to the person who opened its page.

        This never changes the install session. Decisions are posted to the page's own confirm URL, which checks
        everything again.
        """
        http_request: HttpRequest = request._request
        if has_api_credentials(http_request):
            return _refuse(USE_BROWSER, status=403)

        user_id = acting_user_id(request.user)
        if user_id is None:
            return _redirect_to(start_login(http_request, session_id))

        session = get_install_session(session_id)
        if session is None:
            return _refuse(NOT_FOUND, status=404)
        if is_impersonating(request):
            return _refuse(IMPERSONATING, status=403)

        org_context = get_approver_context(http_request, session)
        problem = find_approver_problem(http_request, org_context)
        if org_context is None or problem is ApproverProblem.NOT_ALLOWED:
            return _refuse(NOT_ALLOWED, status=403)
        if problem is not None:
            return _redirect_to(
                get_problem_url(http_request, session, org_context.organization, problem)
            )
        return self._describe(request, session, org_context.organization, user_id=user_id)

    def _describe(
        self,
        request: Request,
        session: InstallSession,
        rpc_organization: RpcOrganization,
        *,
        user_id: int,
    ) -> Response[InstallSessionPage] | Response[DetailResponse]:
        organization: PageOrganization = {
            "name": rpc_organization.name,
            "slug": rpc_organization.slug,
        }
        if session.status is not InstallSessionStatus.PENDING:
            return _respond(_get_result_page(request, session, organization))
        if not is_available(request._request, rpc_organization):
            return _refuse(NOT_FOUND, status=404)

        if session.step is InstallSessionStep.CONFIRM:
            if not has_creator_permission(session):
                return _refuse(CREATOR_LOST_PERMISSION, status=409)
            return _respond(
                _get_confirm_page(request._request, session, organization, user_id=user_id)
            )

        stage: Literal["github", "linking", "elsewhere"]
        if not is_approver(request._request, session):
            stage = "elsewhere"
        elif session.step is InstallSessionStep.LINKING:
            stage = "linking"
        else:
            stage = "github"
        page: ProgressPage = {
            "stage": stage,
            "githubAccount": session.github_org,
            "organization": organization,
        }
        return _respond(page)
