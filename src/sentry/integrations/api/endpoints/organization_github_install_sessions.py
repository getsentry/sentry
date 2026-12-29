import logging
from typing import TypedDict

from django.urls import reverse
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from sentry import features
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import control_silo_endpoint
from sentry.api.bases.organization import ControlSiloOrganizationEndpoint, OrganizationPermission
from sentry.api.exceptions import ResourceDoesNotExist, UserRequired
from sentry.api.permissions import DisallowImpersonatedTokenCreation
from sentry.api.serializers.rest_framework import CamelSnakeSerializer
from sentry.apidocs.response_types import (
    DetailResponse,
    ValidationErrorResponse,
    as_validation_errors,
)
from sentry.auth.principal import acting_user_id, is_acting_user
from sentry.integrations.github.install_session import (
    InstallSessionStatus,
    create_install_session,
    get_connected_account,
    get_install_session,
)
from sentry.organizations.services.organization.model import (
    RpcOrganization,
    RpcUserOrganizationContext,
)
from sentry.ratelimits import backend as ratelimiter
from sentry.seer.agent_token import is_agent_auth
from sentry.utils.http import absolute_uri

logger = logging.getLogger(__name__)

CREATE_LIMIT_PER_USER = 20
CREATE_LIMIT_PER_ORGANIZATION = 60
CREATE_LIMIT_WINDOW = 60 * 60

GITHUB_LOGIN_MAX_LENGTH = 39


class GithubInstallSessionRequest(TypedDict):
    github_org: str


class GithubInstallSessionRequestSerializer(CamelSnakeSerializer[GithubInstallSessionRequest]):
    # Shown to the person who approves, so only the characters of a GitHub login are accepted.
    github_org = serializers.RegexField(
        r"^[A-Za-z0-9_-]+\Z",
        max_length=GITHUB_LOGIN_MAX_LENGTH,
        error_messages={"invalid": "Enter the login of a GitHub organization or user."},
    )


class GithubInstallSessionResponse(TypedDict):
    id: str
    installUrl: str
    userCode: str
    expiresAt: str


class GithubInstallSessionDetailsResponse(TypedDict):
    status: str
    expiresAt: str
    integrationId: str | None
    githubAccount: str | None
    detail: str | None


class GithubInstallSessionPermission(OrganizationPermission):
    scope_map = {
        "GET": ["org:integrations"],
        "POST": ["org:integrations"],
    }


@control_silo_endpoint
@method_decorator(never_cache, name="dispatch")
class OrganizationGithubInstallSessionsEndpoint(ControlSiloOrganizationEndpoint):
    owner = ApiOwner.CODING_WORKFLOWS
    publish_status = {"POST": ApiPublishStatus.PRIVATE}
    permission_classes = (GithubInstallSessionPermission, DisallowImpersonatedTokenCreation)
    requires_user = True

    @extend_schema(request=GithubInstallSessionRequestSerializer)
    def post(
        self,
        request: Request,
        organization: RpcOrganization,
        organization_context: RpcUserOrganizationContext,
    ) -> (
        Response[GithubInstallSessionResponse]
        | Response[DetailResponse]
        | Response[ValidationErrorResponse]
    ):
        """
        Start connecting a GitHub account to an organization.

        `githubOrg` is the login of the GitHub organization or user to connect. This connects nothing by itself. A person has to open `installUrl` in a browser, sign in
        to Sentry, check that the page shows `userCode`, and approve. Poll the session to learn
        the outcome.
        """
        if not features.has(
            "organizations:github-headless-install", organization, actor=request.user
        ):
            raise ResourceDoesNotExist

        # The bot users of Sentry Apps pass requires_user, and would show up as the person who
        # started this.
        user_id = acting_user_id(request.user)
        if user_id is None or request.user.is_sentry_app:
            raise UserRequired

        # Superusers pass the permission check without this, but the approval page only accepts
        # requests from members who have it, so nobody could approve theirs.
        member = organization_context.member
        if (
            member is None
            or member.flags.member_limit__restricted
            or "org:integrations" not in member.scopes
        ):
            return Response(
                {
                    "detail": "You need to be a member of this organization who can manage integrations."
                },
                status=403,
            )

        serializer = GithubInstallSessionRequestSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(as_validation_errors(serializer), status=400)

        if ratelimiter.is_limited(
            f"github-install-session:create:user:{user_id}",
            limit=CREATE_LIMIT_PER_USER,
            window=CREATE_LIMIT_WINDOW,
        ) or ratelimiter.is_limited(
            f"github-install-session:create:org:{organization.id}",
            limit=CREATE_LIMIT_PER_ORGANIZATION,
            window=CREATE_LIMIT_WINDOW,
        ):
            return Response(
                {"detail": "Too many GitHub install sessions were created. Try again later."},
                status=429,
            )

        created_by_agent = is_agent_auth(request.auth)
        session = create_install_session(
            organization_id=organization.id,
            creator_id=user_id,
            created_by_agent=created_by_agent,
            github_org=serializer.validated_data["github_org"],
        )
        logger.info(
            "github.install-session.created",
            extra={
                "organization_id": organization.id,
                "user_id": user_id,
                "created_by_agent": created_by_agent,
            },
        )
        data: GithubInstallSessionResponse = {
            "id": session.id,
            "installUrl": absolute_uri(
                reverse("sentry-github-install-session", kwargs={"session_id": session.id})
            ),
            "userCode": session.user_code,
            "expiresAt": session.expires_at.isoformat(),
        }
        return Response(data, status=201)


@control_silo_endpoint
@method_decorator(never_cache, name="dispatch")
class OrganizationGithubInstallSessionDetailsEndpoint(ControlSiloOrganizationEndpoint):
    owner = ApiOwner.CODING_WORKFLOWS
    publish_status = {"GET": ApiPublishStatus.PRIVATE}
    permission_classes = (GithubInstallSessionPermission,)
    requires_user = True

    def get(
        self,
        request: Request,
        organization: RpcOrganization,
        organization_context: RpcUserOrganizationContext,
        session_id: str,
    ) -> Response[GithubInstallSessionDetailsResponse]:
        """
        Poll a session for its status.

        Only the status is reported while the person works through the browser steps.
        `integrationId` and `githubAccount` are null unless the status is `completed`. A failure's
        `detail` may say how the app is set up on the account that the caller named, but never
        names another GitHub account.
        """
        if not features.has(
            "organizations:github-headless-install", organization, actor=request.user
        ):
            raise ResourceDoesNotExist
        if acting_user_id(request.user) is None:
            raise UserRequired

        session = get_install_session(session_id)
        if (
            session is None
            or session.organization_id != organization.id
            or not is_acting_user(request.user, session.creator_id)
        ):
            raise ResourceDoesNotExist

        integration_id: str | None = None
        github_account: str | None = None
        if session.status is InstallSessionStatus.COMPLETED and session.integration_id is not None:
            integration_id = str(session.integration_id)
            github_account = get_connected_account(session)

        data: GithubInstallSessionDetailsResponse = {
            "status": session.status.value,
            "expiresAt": session.expires_at.isoformat(),
            "integrationId": integration_id,
            "githubAccount": github_account,
            "detail": session.detail,
        }
        return Response(data)
