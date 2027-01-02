from __future__ import annotations

import base64
import re
from collections.abc import Callable, Generator, Sequence
from contextlib import ExitStack, contextmanager, nullcontext
from copy import deepcopy
from dataclasses import dataclass
from datetime import timedelta
from enum import StrEnum
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import patch
from urllib.parse import urlencode
from uuid import uuid4

import pytest
import requests
from django.conf import settings
from django.core import mail
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connections, transaction
from django.http import HttpResponse
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.test import APIClient

from sentry.api.endpoints.seer_models import SEER_MODELS_CACHE_KEY
from sentry.apidocs.hooks import CustomEndpointEnumerator
from sentry.attachments.base import CachedAttachment
from sentry.auth import access
from sentry.auth.superuser import SESSION_KEY, Superuser, get_superuser_access_expiry
from sentry.explore.models import (
    TraceItemAttributeContext,
    TraceItemAttributeTypes,
    TraceItemTypes,
)
from sentry.flags.models import PROVIDER_MAP, ActionEnum, CreatedByTypeEnum, FlagAuditLogModel
from sentry.hybridcloud.outbox.category import OutboxCategory
from sentry.incidents.models.alert_rule import AlertRuleDetectionType
from sentry.incidents.utils.subscription_limits import METRIC_SUBSCRIPTION_FEATURE_FLAGS
from sentry.issues.endpoints.group_tags import GroupTagsEndpoint
from sentry.models.artifactbundle import ProjectArtifactBundle
from sentry.models.custominboundfilter import CustomInboundFilter
from sentry.models.dashboard import DashboardRevision
from sentry.models.eventattachment import EventAttachment
from sentry.models.groupowner import GroupOwner, GroupOwnerType
from sentry.models.groupshare import GroupShare
from sentry.models.organization import Organization
from sentry.models.organizationmember import OrganizationMember
from sentry.notebooks.access import NOTEBOOKS_FEATURE
from sentry.organizations.services.organization import organization_service
from sentry.replays.lib.storage import FilestoreBlob, RecordingSegmentStorageMeta
from sentry.replays.testutils import mock_replay, mock_replay_viewed
from sentry.roles import organization_roles
from sentry.seer import agent_token
from sentry.seer.models.agent_write_grant import SeerAgentWriteGrant
from sentry.seer.signed_seer_api import _resolve_viewer_context
from sentry.service_accounts.models import GRANTABLE_SCOPES, ServiceAccountToken
from sentry.service_accounts.tokens import generate_token as generate_service_account_token
from sentry.service_accounts.tokens import stored_token_fields
from sentry.silo.base import SiloMode
from sentry.snuba.dataset import Dataset
from sentry.snuba.models import SnubaQuery, SnubaQueryEventType
from sentry.testutils.cases import APITestCase, OurLogTestCase
from sentry.testutils.helpers.datetime import freeze_time
from sentry.testutils.helpers.response import close_streaming_response, is_streaming_response
from sentry.testutils.helpers.task_runner import BurstTaskRunner
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.silo import assume_test_silo_mode
from sentry.testutils.skips import requires_snuba
from sentry.utils import json
from sentry.utils.eap import EAP_ITEMS_INSERT_ENDPOINT
from sentry.viewer_context import (
    Actor,
    ActorType,
    SuperuserAccess,
    ViewerContext,
    encode_viewer_context,
    get_viewer_context,
    viewer_context_scope,
)
from sentry.workflow_engine.models.data_condition import Condition
from sentry.workflow_engine.types import DetectorPriorityLevel

SECRET = "test-seer-api-shared-secret-thirty-two-bytes!"
FLAG = "organizations:seer-agent-token-flow"


@override_settings(SEER_API_SHARED_SECRET=SECRET, SENTRY_SELF_HOSTED=False)
class SuperuserAgentTokenTest(APITestCase):
    endpoint = "sentry-api-0-organization-agent-token"

    def setUp(self) -> None:
        super().setUp()
        self.employee = self.create_user(is_superuser=True, is_staff=True)
        self.org = self.create_organization()
        self.path = f"/api/0/organizations/{self.org.slug}/"

    def _chat_authorization(self) -> SuperuserAccess:
        self.login_as(self.employee, superuser=True)
        resolved_contexts: list[ViewerContext] = []
        with (
            self.feature([FLAG, "organizations:seer-explorer"]),
            patch(
                "sentry.seer.agent.client.has_seer_access_with_detail", return_value=(True, None)
            ),
            patch("sentry.receivers.outbox.cell.make_agent_chat_request") as outbound,
        ):
            outbound.return_value.status = 200
            outbound.return_value.json.return_value = {"run_id": 123}

            def capture_context(*_args: Any, **kwargs: Any) -> Any:
                resolved = _resolve_viewer_context(kwargs["viewer_context"])
                assert resolved is not None
                resolved_contexts.append(resolved)
                return outbound.return_value

            outbound.side_effect = capture_context
            response = self.client.post(
                f"{self.path}seer/explorer-chat/", {"query": "List projects"}, format="json"
            )
        assert response.status_code == 200, response.content
        grant = resolved_contexts[0].actor.superuser
        assert grant is not None
        return grant

    def _mint(self, grant: SuperuserAccess | None) -> Response:
        viewer = encode_viewer_context(
            ViewerContext(
                actor=Actor(type=ActorType.USER, actor_id=self.employee.id, superuser=grant),
                organization_id=self.org.id,
            ),
            key=SECRET,
        )
        response: Response = APIClient().post(
            f"/api/0/organizations/{self.org.slug}/agent/token/",
            {"sessionId": "123"},
            format="json",
            HTTP_X_VIEWER_CONTEXT=viewer,
        )
        return response

    def _read(self, token: str, path: str | None = None) -> Response:
        response: Response = APIClient().get(
            path or self.path, HTTP_AUTHORIZATION=f"Bearer {token}"
        )
        return response

    def test_chat_to_mint_to_read_without_membership(self) -> None:
        assert not OrganizationMember.objects.filter(
            organization=self.org, user_id=self.employee.id
        ).exists()
        grant = self._chat_authorization()
        project = self.create_project(organization=self.org)
        group = self.create_group(project=project)
        with self.feature(FLAG):
            minted = self._mint(grant)
            assert minted.status_code == 200, minted.content
            response = self._read(minted.data["token"])
            issue_response = self._read(minted.data["token"], f"/api/0/issues/{group.id}/")
        assert response.status_code == 200, response.content
        assert response.data["id"] == str(self.org.id)
        assert issue_response.status_code == 200, issue_response.content
        assert issue_response.data["id"] == str(group.id)
        claims = agent_token.decode_agent_token(minted.data["token"])
        assert set(claims["scopes"]) <= agent_token.readonly_scopes()
        assert claims["superuser"] == {"expires_at": grant.expires_at}
        assert claims["exp"] <= grant.expires_at

    def test_identity_alone_does_not_delegate_superuser(self) -> None:
        self._chat_authorization()
        with self.feature(FLAG):
            assert self._mint(None).status_code == 403

    def test_nonmember_superuser_project_indexes_are_org_bound(self) -> None:
        assert not OrganizationMember.objects.filter(
            organization=self.org, user_id=self.employee.id
        ).exists()
        project = self.create_project(organization=self.org)
        other_org = self.create_organization()
        self.create_project(organization=other_org)
        grant = self._chat_authorization()
        with self.feature(FLAG):
            minted = self._mint(grant)
            assert minted.status_code == 200, minted.content
            global_response = self._read(minted.data["token"], "/api/0/projects/")
            org_response = self._read(minted.data["token"], f"{self.path}projects/")

        assert global_response.status_code == 200, global_response.content
        assert org_response.status_code == 200, org_response.content
        assert {int(item["id"]) for item in global_response.data} == {project.id}
        assert {int(item["id"]) for item in org_response.data} == {project.id}

    def test_elevated_browser_can_also_mint_a_usable_token(self) -> None:
        self.login_as(self.employee, superuser=True)
        with self.feature(FLAG):
            minted = self.client.post(
                f"{self.path}agent/token/", {"sessionId": "123"}, format="json"
            )
            assert minted.status_code == 200, minted.content
            assert self._read(minted.data["token"]).status_code == 200

    def test_elevated_member_keeps_approved_agent_writes(self) -> None:
        self.create_member(user=self.employee, organization=self.org, role="owner")
        self.create_seer_agent_write_grant(
            organization=self.org, user=self.employee, session_id="123", scope_list=["org:write"]
        )
        self.login_as(self.employee, superuser=True)
        with self.feature(FLAG):
            minted = self.client.post(
                f"{self.path}agent/token/", {"sessionId": "123"}, format="json"
            )
            assert minted.status_code == 200, minted.content
            claims = agent_token.decode_agent_token(minted.data["token"])
            assert "superuser" not in claims
            assert "org:write" in claims["scopes"]
            client = APIClient()
            client.credentials(HTTP_AUTHORIZATION=f"Bearer {minted.data['token']}")
            assert client.put(self.path, {}, format="json").status_code == 200

    def test_invalid_expiry_cannot_mint(self) -> None:
        self._chat_authorization()
        with self.feature(FLAG):
            assert self._mint(SuperuserAccess(expires_at=True)).status_code == 401

    def test_expired_elevation_cannot_mint_or_be_used(self) -> None:
        grant = self._chat_authorization()
        with self.feature(FLAG):
            minted = self._mint(grant)
            assert minted.status_code == 200, minted.content
            with freeze_time(timezone.now() + timedelta(minutes=6)):
                assert self._mint(grant).status_code == 401
                assert self._read(minted.data["token"]).status_code == 401

    def test_current_user_privilege_is_rechecked_without_cache_clear(self) -> None:
        self._assert_revoked({"is_superuser": False})

    def test_inactive_user_cannot_use_elevation(self) -> None:
        self._assert_revoked({"is_active": False})

    def test_suspended_user_cannot_use_elevation(self) -> None:
        self._assert_revoked({"is_suspended": True})

    def _assert_revoked(self, changes: dict[str, object]) -> None:
        grant = self._chat_authorization()
        with self.feature(FLAG):
            minted = self._mint(grant)
            assert minted.status_code == 200, minted.content
            with assume_test_silo_mode(SiloMode.CONTROL):
                self.employee.update(**changes)
            assert self._mint(grant).status_code == 403
            assert self._read(minted.data["token"]).status_code == 401

    def test_delegated_token_cannot_write_remint_or_cross_org(self) -> None:
        self._assert_read_only_delegated_token()

    def test_writable_browser_cannot_delegate_agent_writes(self) -> None:
        self.add_user_permission(self.employee, "superuser.write")
        with self.options({"superuser.read-write.ga-rollout": True}):
            self._assert_read_only_delegated_token()

    def _assert_read_only_delegated_token(self) -> None:
        grant = self._chat_authorization()
        other_org = self.create_organization()
        self.create_seer_agent_write_grant(
            organization=self.org, user=self.employee, session_id="123", scope_list=["org:write"]
        )
        with self.feature(FLAG):
            minted = self._mint(grant)
            assert minted.status_code == 200, minted.content
            assert set(minted.data["scopes"]) <= agent_token.readonly_scopes()
            client = APIClient()
            client.credentials(HTTP_AUTHORIZATION=f"Bearer {minted.data['token']}")
            assert client.put(self.path, {}, format="json").status_code == 403
            assert (
                client.post(
                    f"{self.path}agent/token/", {"sessionId": "123"}, format="json"
                ).status_code
                == 403
            )
            assert client.get(f"/api/0/organizations/{other_org.slug}/").status_code == 403

    def test_customer_policy_is_rechecked(self) -> None:
        grant = self._chat_authorization()
        with self.feature(FLAG):
            minted = self._mint(grant)
            assert minted.status_code == 200, minted.content
            with patch("sentry.auth.superuser.should_allow_superuser_access", return_value=False):
                assert self._mint(grant).status_code == 401
                assert self._read(minted.data["token"]).status_code == 401

    @override_settings(VALIDATE_SUPERUSER_ACCESS_CATEGORY_AND_REASON=True)
    def test_delegation_requires_existing_org_approval(self) -> None:
        with self.settings(VALIDATE_SUPERUSER_ACCESS_CATEGORY_AND_REASON=False):
            self.login_as(self.employee, superuser=True)
        request = self.make_request(user=self.employee)
        request.auth = None
        request.session = self.client.session
        request.COOKIES = {name: value.value for name, value in self.client.cookies.items()}
        request.superuser = Superuser(request)
        org_context = organization_service.get_organization_by_id(
            id=self.org.id, user_id=self.employee.id
        )
        assert org_context is not None
        with self.feature(FLAG):
            with viewer_context_scope(
                ViewerContext(actor=Actor(type=ActorType.USER, actor_id=self.employee.id))
            ):
                access.from_request_org_and_scopes(
                    request=request, rpc_user_org_context=org_context
                )
                viewer = get_viewer_context()
                assert viewer is not None
                assert viewer.actor.superuser is None

                request.superuser.authorize_org(
                    self.org.slug, "for_unit_test", "Testing delegated access"
                )
                access.from_request_org_and_scopes(
                    request=request, rpc_user_org_context=org_context
                )
                viewer = get_viewer_context()
                assert viewer is not None
                grant = viewer.actor.superuser
            assert grant is not None
            assert self._mint(grant).status_code == 200

    def test_delegation_does_not_renew_idle_expiry(self) -> None:
        self.login_as(self.employee, superuser=True)
        request = self.make_request(user=self.employee)
        request.auth = None
        request.session = self.client.session
        request.COOKIES = {name: value.value for name, value in self.client.cookies.items()}
        request.superuser = Superuser(request)
        idle_expiry = timezone.now() + timedelta(seconds=30)
        request.session[SESSION_KEY]["idl"] = str(idle_expiry.timestamp())
        with self.feature(FLAG):
            expiry = get_superuser_access_expiry(request.superuser, self.org.id)
            assert expiry is not None
            grant = SuperuserAccess(expires_at=expiry)
            minted = self._mint(grant)
            assert minted.status_code == 200, minted.content
            claims = agent_token.decode_agent_token(minted.data["token"])
            assert claims["exp"] <= int(idle_expiry.timestamp())
            with freeze_time(idle_expiry + timedelta(seconds=1)):
                assert self._mint(grant).status_code == 401
                assert self._read(minted.data["token"]).status_code == 401


class MatrixAuthentication(StrEnum):
    SESSION = "session"
    USER_TOKEN = "user_token"
    VIEWER_CONTEXT = "viewer_context"
    AGENT_TOKEN = "agent_token"
    SCOPED_DOWN_AGENT_TOKEN = "scoped_down_agent_token"
    APPROVED_AGENT_TOKEN = "approved_agent_token"
    SERVICE_ACCOUNT_VIEWER_CONTEXT = "service_account_viewer_context"
    SERVICE_ACCOUNT_TOKEN = "service_account_token"


# The same service account, authenticated through each path. Both must give every row the
# same outcome, except the rows in SERVICE_ACCOUNT_TOKEN_USER_REQUIRED.
SERVICE_ACCOUNT_AUTHENTICATIONS = (
    MatrixAuthentication.SERVICE_ACCOUNT_VIEWER_CONTEXT,
    MatrixAuthentication.SERVICE_ACCOUNT_TOKEN,
)


@dataclass(frozen=True)
class PublicGetEndpoint:
    path_template: str
    endpoint_name: str
    allowed_scopes: frozenset[str]
    silo_mode: SiloMode | None

    @property
    def test_id(self) -> str:
        return self.endpoint_name.removesuffix("Endpoint")


@dataclass(frozen=True)
class PublicMutationEndpoint:
    path_template: str
    endpoint_name: str
    method: str
    allowed_scopes: frozenset[str]
    silo_mode: SiloMode | None
    idempotent: bool = False

    @property
    def test_id(self) -> str:
        return f"{self.endpoint_name.removesuffix('Endpoint')}_{self.method.lower()}"


def _declared_scopes(view: type[Any], method: str) -> frozenset[str]:
    scopes: set[str] = set()
    for permission_class in view.permission_classes:
        scopes.update(getattr(permission_class, "scope_map", {}).get(method, ()))
    assert scopes, (view.__name__, method)
    return frozenset(scopes)


def _discover_endpoints(
    enumerator: CustomEndpointEnumerator,
) -> list[tuple[str, str, str, Any]]:
    discover = cast(
        "Callable[[object, str], list[tuple[str, str, str, Any]]]",
        enumerator._get_api_endpoints,
    )
    return discover(enumerator.patterns, "")


class _CollectionSafeEndpointEnumerator(CustomEndpointEnumerator):
    """Inspect declared HTTP methods without constructing every endpoint view."""

    def get_allowed_methods(self, callback: Any) -> list[str]:
        if hasattr(callback, "actions"):
            method_names = callback.initkwargs.get(
                "http_method_names", callback.cls.http_method_names
            )
            methods = set(callback.actions) & set(method_names)
        else:
            method_names = callback.initkwargs.get(
                "http_method_names", callback.cls.http_method_names
            )
            methods = {method for method in method_names if hasattr(callback.cls, method)}
        return [
            method.upper()
            for method in methods
            if method.upper() not in {"OPTIONS", "HEAD", "TRACE", "CONNECT"}
        ]


def _public_get_endpoints() -> tuple[PublicGetEndpoint, ...]:
    """Return every canonical public GET endpoint from Sentry's live URL metadata.

    Group endpoints have both legacy ``/issues/{id}/`` and organization-qualified
    routes backed by the same view. Code Mode exposes the organization-qualified form,
    so omit only the duplicate legacy spelling.
    """
    enumerator = _CollectionSafeEndpointEnumerator()
    endpoints: dict[tuple[str, str], PublicGetEndpoint] = {}
    discovered = _discover_endpoints(enumerator)
    for path, _path_regex, method, callback in discovered:
        view = callback.view_class
        status = view.publish_status.get(method)
        if (
            method != "GET"
            or not path.startswith("/api/0/")
            or path.startswith("/api/0/{var}/")
            or status is None
            or not status.is_published
        ):
            continue

        allowed_scopes: set[str] = set()
        for permission_class in view.permission_classes:
            scope_map = getattr(permission_class, "scope_map", {})
            allowed_scopes.update(scope_map.get(method, ()))

        silo_limit = getattr(view, "silo_limit", None)
        silo_modes: frozenset[SiloMode] = getattr(silo_limit, "modes", frozenset())
        silo_mode = (
            SiloMode.CONTROL
            if SiloMode.CONTROL in silo_modes and SiloMode.CELL not in silo_modes
            else None
        )
        endpoint = PublicGetEndpoint(path, view.__name__, frozenset(allowed_scopes), silo_mode)
        endpoints.setdefault((path, method), endpoint)
    assert endpoints, [
        (path, method, callback.view_class.__name__)
        for path, _path_regex, method, callback in discovered[:10]
    ]
    return tuple(sorted(endpoints.values(), key=lambda endpoint: endpoint.path_template))


PUBLIC_GET_ENDPOINTS = _public_get_endpoints()


def _public_mutation_endpoints() -> tuple[PublicMutationEndpoint, ...]:
    """Return every authenticated public non-GET operation and its declared scopes."""
    enumerator = _CollectionSafeEndpointEnumerator()
    endpoints: dict[tuple[str, str], PublicMutationEndpoint] = {}
    discovered = _discover_endpoints(enumerator)
    for path, _path_regex, method, callback in discovered:
        view = callback.view_class
        status = view.publish_status.get(method)
        if (
            method == "GET"
            or not path.startswith("/api/0/")
            or path.startswith("/api/0/{var}/")
            or status is None
            or not status.is_published
            or not view.authentication_classes
        ):
            continue

        allowed_scopes: set[str] = set()
        for permission_class in view.permission_classes:
            scope_map = getattr(permission_class, "scope_map", {})
            allowed_scopes.update(scope_map.get(method, ()))
        assert allowed_scopes, (path, method, view.__name__)

        silo_limit = getattr(view, "silo_limit", None)
        silo_modes: frozenset[SiloMode] = getattr(silo_limit, "modes", frozenset())
        silo_mode = (
            SiloMode.CONTROL
            if SiloMode.CONTROL in silo_modes and SiloMode.CELL not in silo_modes
            else None
        )
        endpoint = PublicMutationEndpoint(
            path,
            view.__name__,
            method,
            frozenset(allowed_scopes),
            silo_mode,
            idempotent=method in (view.idempotent_methods or ()),
        )
        endpoints.setdefault((path, method), endpoint)
    assert endpoints
    return tuple(
        sorted(
            endpoints.values(),
            key=lambda endpoint: (endpoint.path_template, endpoint.method),
        )
    )


PUBLIC_MUTATION_ENDPOINTS = _public_mutation_endpoints()


# These are the private Sentry endpoints intentionally exposed as Code Mode helpers.
# Keep them explicit: unlike the public matrix, private API discovery would pull in
# implementation-only routes that Seer never calls.
PRIVATE_HELPER_GET_ENDPOINTS = (
    PublicGetEndpoint(
        "/api/0/issues/{issue_id}/tags/",
        GroupTagsEndpoint.__name__,
        _declared_scopes(GroupTagsEndpoint, "GET"),
        None,
    ),
)


USER_GLOBAL_GET_ENDPOINTS = (
    PublicGetEndpoint(
        "/api/0/users/me/organizations/",
        "UserOrganizationsEndpoint",
        frozenset(),
        SiloMode.CELL,
    ),
    PublicGetEndpoint(
        "/api/0/users/me/organization-integrations/",
        "UserOrganizationIntegrationsEndpoint",
        frozenset(),
        SiloMode.CONTROL,
    ),
    PublicGetEndpoint(
        "/api/0/users/me/user-identities/",
        "UserIdentityConfigEndpoint",
        frozenset(),
        SiloMode.CONTROL,
    ),
    PublicGetEndpoint(
        "/api/0/users/me/regions/",
        "UserRegionsEndpoint",
        frozenset(),
        SiloMode.CONTROL,
    ),
    PublicGetEndpoint(
        "/api/0/users/me/notification-options/",
        "UserNotificationSettingsOptionsEndpoint",
        frozenset(),
        SiloMode.CONTROL,
    ),
    PublicGetEndpoint(
        "/api/0/users/me/notification-providers/",
        "UserNotificationSettingsProvidersEndpoint",
        frozenset(),
        SiloMode.CONTROL,
    ),
    PublicGetEndpoint(
        "/api/0/users/me/notifications/email/",
        "UserNotificationEmailEndpoint",
        frozenset(),
        SiloMode.CONTROL,
    ),
    PublicGetEndpoint(
        "/api/0/users/me/identities/",
        "UserIdentityEndpoint",
        frozenset(),
        SiloMode.CONTROL,
    ),
    PublicGetEndpoint(
        "/api/0/users/me/",
        "UserDetailsEndpoint",
        frozenset(),
        SiloMode.CONTROL,
    ),
)


# Everything not listed here must return 200 for the real session user. SCIM routes
# intentionally require a SCIM integration credential instead of these authentication
# modes, but still must reach and reject at that credential boundary.
OUTER_BOUNDARY_GET_STATUSES = {
    "OrganizationSCIMMemberDetails": 403,
    "OrganizationSCIMMemberIndex": 403,
    "OrganizationSCIMResourceTypeDetails": 403,
    "OrganizationSCIMResourceTypeIndex": 403,
    "OrganizationSCIMSchemaDetails": 403,
    "OrganizationSCIMServiceProviderConfig": 403,
    "OrganizationSCIMTeamDetails": 403,
    "OrganizationSCIMTeamIndex": 403,
}


# These operations cannot produce a successful browser-user control without the
# credential, extension registration, or backing service named here. Every other
# mutation must really succeed.
OUTER_BOUNDARY_MUTATION_STATUSES = {
    ("NotificationActionsDetailsEndpoint", "PUT"): 400,
    ("NotificationActionsIndexEndpoint", "POST"): 400,
    ("OrganizationSCIMMemberDetails", "DELETE"): 403,
    ("OrganizationSCIMMemberDetails", "PATCH"): 403,
    ("OrganizationSCIMMemberIndex", "POST"): 403,
    ("OrganizationSCIMTeamDetails", "DELETE"): 403,
    ("OrganizationSCIMTeamDetails", "PATCH"): 403,
    ("OrganizationSCIMTeamIndex", "POST"): 403,
    ("ProjectPreprodSizeAnalysisSkipStatusCheckEndpoint", "POST"): 400,
    ("ProjectPreprodSnapshotSkipStatusCheckEndpoint", "POST"): 400,
}

AGENT_SUDO_BOUNDARY_MUTATIONS = frozenset({("TeamDetailsEndpoint", "DELETE")})

_OUTBOX_TABLES = frozenset({"sentry_controloutbox", "sentry_regionoutbox"})
# A replayed idempotent write may enqueue these: they replicate the object's current
# state, so a second message for an unchanged row is a no-op. Audit log entries,
# signals, and other events are not.
REPLAY_SAFE_OUTBOX_CATEGORIES = frozenset(
    category for category in OutboxCategory if category.name.endswith("_UPDATE")
)

# Tasks that recompute derived state from the database, so running one again after an
# unchanged write leaves the same result.
REPLAY_CONVERGING_TASKS = frozenset({"sentry.tasks.update_code_owners_schema"})

_INSERT_TABLE = re.compile(r'^\s*INSERT INTO "?([\w.]+)"?', re.IGNORECASE)

# Public rows that are also user-global: agent tokens and service accounts must never read
# a person's account, so those credentials are denied rather than matching the oracle.
# `/users/me/` answers a service account with the account itself, in the user shape.
SERVICE_ACCOUNT_SELF_ENDPOINT_NAMES = frozenset({"UserDetailsEndpoint"})

USER_GLOBAL_ENDPOINT_NAMES = frozenset(
    endpoint.endpoint_name for endpoint in USER_GLOBAL_GET_ENDPOINTS
)
NON_PERSON_AUTHENTICATIONS = frozenset(
    {
        MatrixAuthentication.AGENT_TOKEN,
        MatrixAuthentication.SCOPED_DOWN_AGENT_TOKEN,
        *SERVICE_ACCOUNT_AUTHENTICATIONS,
    }
)
# Org auth tokens can only be managed without a token (a session, or a viewer context,
# which carries no token either) or by an OAuth application token with `org:tokens`. Every
# other matrix credential must be denied.
SESSION_OR_OAUTH_APP_ONLY_ENDPOINTS = frozenset(
    {"OrganizationAuthTokenDetailsEndpoint", "OrganizationAuthTokensEndpoint"}
)
TOKENLESS_AUTHENTICATIONS = frozenset(
    {MatrixAuthentication.SESSION, MatrixAuthentication.VIEWER_CONTEXT}
)


# Oracle: an owner token with the account's scopes. The account has `all_projects`, so it
# should reach every project the owner does. User-global routes must deny it, since it has
# no user.
SERVICE_ACCOUNT_SCOPES = frozenset(organization_roles.get("owner").scopes & GRANTABLE_SCOPES)


class ServiceAccountGap(StrEnum):
    NO_TEAM_ACCESS = "service accounts reach no teams in v1"
    NO_FILE_DOWNLOAD = "has_download_permission requires a user, so service accounts get 403"


# Rows that don't match the oracle yet. Strict, so a fixed row fails until removed here.
SERVICE_ACCOUNT_KNOWN_GAPS: dict[str, ServiceAccountGap] = {
    "ExternalTeam_post": ServiceAccountGap.NO_TEAM_ACCESS,
    "ExternalTeamDetails_delete": ServiceAccountGap.NO_TEAM_ACCESS,
    "ExternalTeamDetails_put": ServiceAccountGap.NO_TEAM_ACCESS,
    "ProjectArtifactBundleFileDetails": ServiceAccountGap.NO_FILE_DOWNLOAD,
    "ProjectTeamDetails_delete": ServiceAccountGap.NO_TEAM_ACCESS,
    "TeamDetails": ServiceAccountGap.NO_TEAM_ACCESS,
    "TeamDetails_delete": ServiceAccountGap.NO_TEAM_ACCESS,
    "TeamDetails_put": ServiceAccountGap.NO_TEAM_ACCESS,
    "TeamMembers": ServiceAccountGap.NO_TEAM_ACCESS,
    "TeamProjects": ServiceAccountGap.NO_TEAM_ACCESS,
}

# Rows that act on the caller as a person (saved views, stars, personal inbox or team, a
# Sentry App request that names the acting user, editing or deleting a Sentry App), manage members
# (including SCIM), create a project, change org-wide settings or touch data forwarding,
# which service accounts can't do for now. A service account is denied with user-required
# instead of matching the oracle.
SERVICE_ACCOUNT_USER_REQUIRED = frozenset(
    {
        "DataForwardingDetails_delete",
        "DataForwardingDetails_put",
        "DataForwardingIndex",
        "DataForwardingIndex_post",
        "OrganizationDashboardsStarred",
        "OrganizationDetails_put",
        "OrganizationGroupSearchViews_post",
        "OrganizationInboxCount",
        "OrganizationInboxIndex",
        "OrganizationInboxIndex_delete",
        "OrganizationInboxIndex_put",
        "OrganizationInboxItemEvents",
        "OrganizationMemberDetails",
        "OrganizationMemberDetails_delete",
        "OrganizationMemberDetails_put",
        "OrganizationMemberIndex_post",
        "OrganizationMemberTeamDetails_delete",
        "OrganizationMemberTeamDetails_post",
        "OrganizationMemberTeamDetails_put",
        "OrganizationProjects_post",
        "OrganizationSCIMMemberDetails",
        "OrganizationSCIMMemberDetails_delete",
        "OrganizationSCIMMemberDetails_patch",
        "OrganizationSCIMMemberIndex",
        "OrganizationSCIMMemberIndex_post",
        "OrganizationSCIMResourceTypeDetails",
        "OrganizationSCIMResourceTypeIndex",
        "OrganizationSCIMSchemaDetails",
        "OrganizationSCIMServiceProviderConfig",
        "OrganizationSCIMTeamDetails",
        "OrganizationSCIMTeamDetails_delete",
        "OrganizationSCIMTeamDetails_patch",
        "OrganizationSCIMTeamIndex",
        "OrganizationSCIMTeamIndex_post",
        "OrganizationStarredServiceSpans_delete",
        "OrganizationStarredServiceSpans_post",
        "SentryAppDetails_delete",
        "SentryAppDetails_put",
        "SentryAppInstallationExternalIssueActions_post",
        "SentryAppInstallationExternalRequests",
        "TeamProjects_post",
    }
)

# Rows that start a Seer run. Seer's callbacks get a viewer context that names the service
# account but not the token, so the token's narrower scopes would be lost. Only the token is
# denied with user-required; the service account's viewer context still matches the oracle.
SERVICE_ACCOUNT_TOKEN_USER_REQUIRED = frozenset({"GroupAutofix_post"})


PUBLIC_GET_AUTHENTICATIONS = (
    MatrixAuthentication.SESSION,
    MatrixAuthentication.USER_TOKEN,
    MatrixAuthentication.VIEWER_CONTEXT,
    MatrixAuthentication.AGENT_TOKEN,
    MatrixAuthentication.SCOPED_DOWN_AGENT_TOKEN,
    *SERVICE_ACCOUNT_AUTHENTICATIONS,
)
PUBLIC_MUTATION_AUTHENTICATIONS = tuple(MatrixAuthentication)


@override_settings(SEER_API_SHARED_SECRET=SECRET)
class OrganizationAgentTokenTest(APITestCase):
    endpoint = "sentry-api-0-organization-agent-token"

    def setUp(self) -> None:
        super().setUp()
        self.owner = self.create_user()
        self.org = self.create_organization(owner=self.owner)

    def _mint(self, **data: object) -> Response:
        response: Response = self.client.post(
            f"/api/0/organizations/{self.org.slug}/agent/token/", data=data, format="json"
        )
        return response

    def _assert_user_global_get_denied(self, endpoint: PublicGetEndpoint) -> None:
        self.login_as(self.owner)
        with self.feature(FLAG):
            bearer = self._mint(sessionId="user-global-boundary").data["token"]
            assert endpoint.silo_mode is not None
            with assume_test_silo_mode(endpoint.silo_mode):
                session_response = self.client.get(endpoint.path_template)
                agent_response = APIClient().get(
                    endpoint.path_template,
                    HTTP_AUTHORIZATION=f"Bearer {bearer}",
                )

        assert session_response.status_code == 200, session_response.content
        assert agent_response.status_code == 403, agent_response.content
        assert "insufficient_scope" not in agent_response.get("WWW-Authenticate", "")

    def _grant(
        self,
        *,
        organization: Organization | None = None,
        session_id: str = "s1",
        scopes: Sequence[str] = ("org:write",),
    ) -> SeerAgentWriteGrant:
        return self.create_seer_agent_write_grant(
            organization=organization or self.org,
            user=self.owner,
            session_id=session_id,
            scope_list=list(scopes),
        )

    def test_mint_defaults_to_readonly_and_default_writes(self) -> None:
        self.login_as(self.owner)
        with self.feature(FLAG):
            resp = self._mint(sessionId="s1")
        assert resp.status_code == 200, resp.content
        claims = agent_token.decode_agent_token(resp.data["token"])
        assert claims["ver"] == agent_token.AGENT_TOKEN_VERSION
        assert claims["sub"] == f"user:{self.owner.id}"
        assert claims["org"] == self.org.id
        assert claims["sid"] == "s1"
        assert "org:write" not in claims["scopes"]
        assert "event:write" not in claims["scopes"]
        assert "seer:write" in claims["scopes"]
        assert set(claims["scopes"]) <= (
            agent_token.readonly_scopes() | agent_token.AGENT_DEFAULT_WRITE_SCOPES
        )

    def test_feature_off_is_not_found(self) -> None:
        self.login_as(self.owner)
        assert self._mint(sessionId="s1").status_code == 404

    def test_session_id_required(self) -> None:
        self.login_as(self.owner)
        with self.feature(FLAG):
            assert self._mint().status_code == 400

    def test_non_object_body_rejected(self) -> None:
        self.login_as(self.owner)
        with self.feature(FLAG):
            response = self.client.post(
                f"/api/0/organizations/{self.org.slug}/agent/token/",
                data=["not", "an", "object"],
                format="json",
            )
        assert response.status_code == 400
        assert response.data == {"detail": "Request body must be an object."}

    def test_session_id_too_long_rejected(self) -> None:
        self.login_as(self.owner)
        with self.feature(FLAG):
            assert self._mint(sessionId="x" * 129).status_code == 400

    def test_requested_scopes_non_string_rejected(self) -> None:
        self.login_as(self.owner)
        with self.feature(FLAG):
            assert self._mint(sessionId="s1", requestedScopes=[{"a": 1}]).status_code == 400

    def test_identity_comes_from_request_not_body(self) -> None:
        # A foreign userId/org in the body must be ignored: the token is always minted
        # for the authenticated user.
        other = self.create_user()
        self.login_as(self.owner)
        with self.feature(FLAG):
            resp = self._mint(sessionId="s1", userId=other.id, org=999999)
        claims = agent_token.decode_agent_token(resp.data["token"])
        assert claims["sub"] == f"user:{self.owner.id}"
        assert claims["org"] == self.org.id

    def test_sentry_app_installation_token_cannot_mint(self) -> None:
        integration = self.create_internal_integration(
            organization=self.org,
            scopes=("org:read",),
        )
        token = self.create_internal_integration_token(
            user=self.owner,
            internal_integration=integration,
        )

        with self.feature(FLAG):
            response = self.client.post(
                f"/api/0/organizations/{self.org.slug}/agent/token/",
                data={"sessionId": "s1"},
                format="json",
                HTTP_AUTHORIZATION=f"Bearer {token.token}",
            )

        assert response.status_code == 403, response.content

    def test_approved_grant_is_folded_into_token(self) -> None:
        self._grant(session_id="s1", scopes=["org:write"])
        self.login_as(self.owner)
        with self.feature(FLAG):
            resp = self._mint(sessionId="s1")
        claims = agent_token.decode_agent_token(resp.data["token"])
        assert "org:write" in claims["scopes"]

    def test_oauth_caller_capped_by_token_scopes(self) -> None:
        # The owner has org:write by role and an approved grant for it, but the OAuth
        # token used to mint only carries org:read -> the minted token cannot exceed it.
        self._grant(session_id="s1", scopes=["org:write"])
        with assume_test_silo_mode(SiloMode.CONTROL):
            token = self.create_user_auth_token(user=self.owner, scope_list=["org:read"])
        with self.feature(FLAG):
            resp = self.client.post(
                f"/api/0/organizations/{self.org.slug}/agent/token/",
                data={"sessionId": "s1"},
                format="json",
                HTTP_AUTHORIZATION=f"Bearer {token.plaintext_token}",
            )
        assert resp.status_code == 200, resp.content
        claims = agent_token.decode_agent_token(resp.data["token"])
        assert "org:write" not in claims["scopes"]

    def test_agent_token_cannot_mint(self) -> None:
        self.login_as(self.owner)
        with self.feature(FLAG):
            minted = self._mint(sessionId="s1")
        agent_bearer = minted.data["token"]
        with self.feature(FLAG):
            resp = self.client.post(
                f"/api/0/organizations/{self.org.slug}/agent/token/",
                data={"sessionId": "s2"},
                format="json",
                HTTP_AUTHORIZATION=f"Bearer {agent_bearer}",
            )
        assert resp.status_code == 403, resp.content

    @pytest.mark.seer_agent_token_matrix
    def test_end_to_end_denial_approval_remint_succeeds(self) -> None:
        # The complete state transition: a read-only JWT is denied, browser approval
        # persists a session grant, and only a newly minted JWT receives the write scope.
        self.login_as(self.owner)
        with self.feature(FLAG):
            initial_token = self._mint(sessionId="s1").data["token"]
            initial_claims = agent_token.decode_agent_token(initial_token)
            assert "org:write" not in initial_claims["scopes"]

            denied = self.client.put(
                f"/api/0/organizations/{self.org.slug}/",
                data={},
                format="json",
                HTTP_AUTHORIZATION=f"Bearer {initial_token}",
            )
            assert denied.status_code == 403, denied.content
            assert (
                denied["WWW-Authenticate"] == 'Bearer error="insufficient_scope", scope="org:write"'
            )

            approval = self.client.post(
                f"/api/0/organizations/{self.org.slug}/agent/approve/",
                data={"sessionId": "s1", "scopes": ["org:write"]},
                format="json",
            )
            assert approval.status_code == 200, approval.content

            original_token_still_denied = self.client.put(
                f"/api/0/organizations/{self.org.slug}/",
                data={},
                format="json",
                HTTP_AUTHORIZATION=f"Bearer {initial_token}",
            )
            assert original_token_still_denied.status_code == 403
            assert (
                original_token_still_denied["WWW-Authenticate"]
                == 'Bearer error="insufficient_scope", scope="org:write"'
            )

            elevated_token = self._mint(sessionId="s1").data["token"]
            elevated_claims = agent_token.decode_agent_token(elevated_token)
            assert elevated_token != initial_token
            assert "org:write" in elevated_claims["scopes"]

            write = self.client.put(
                f"/api/0/organizations/{self.org.slug}/",
                data={},
                format="json",
                HTTP_AUTHORIZATION=f"Bearer {elevated_token}",
            )
        assert write.status_code == 200

    def test_token_is_rejected_against_a_different_org(self) -> None:
        # A token minted for org A (carrying an org:write granted for A) must not be
        # honored against org B, even though the same user is also an owner of B.
        other_org = self.create_organization(owner=self.owner)
        self._grant(session_id="s1", scopes=["org:write"])
        self.login_as(self.owner)
        with self.feature(FLAG):
            token = self._mint(sessionId="s1").data["token"]
            write = self.client.put(
                f"/api/0/organizations/{other_org.slug}/",
                data={},
                format="json",
                HTTP_AUTHORIZATION=f"Bearer {token}",
            )
        assert write.status_code == 403

    @pytest.mark.seer_agent_token_matrix
    def test_agent_token_cannot_create_an_organization(self) -> None:
        self.login_as(self.owner)

        with self.feature(FLAG):
            readonly_token = self._mint(sessionId="s1").data["token"]
            with assume_test_silo_mode(SiloMode.CONTROL):
                readonly_response = APIClient().post(
                    "/api/0/organizations/",
                    data={"name": "Outside Token Organization"},
                    format="json",
                    HTTP_AUTHORIZATION=f"Bearer {readonly_token}",
                )

            self._grant(session_id="s1", scopes=["org:write"])
            approved_token = self._mint(sessionId="s1").data["token"]
            with assume_test_silo_mode(SiloMode.CONTROL):
                approved_response = APIClient().post(
                    "/api/0/organizations/",
                    data={"name": "Outside Token Organization"},
                    format="json",
                    HTTP_AUTHORIZATION=f"Bearer {approved_token}",
                )

        for response in (readonly_response, approved_response):
            assert response.status_code == 403
            assert "insufficient_scope" not in response.get("WWW-Authenticate", "")

    def _assert_agent_token_cannot_use_user_account_or_relocation_workflows(
        self, authentication: MatrixAuthentication
    ) -> None:
        assert authentication in {
            MatrixAuthentication.AGENT_TOKEN,
            MatrixAuthentication.SCOPED_DOWN_AGENT_TOKEN,
            MatrixAuthentication.APPROVED_AGENT_TOKEN,
        }
        self.login_as(self.owner)

        with self.feature(FLAG):
            session_id = f"disallowed-workflows-{authentication.value}"
            mint_payload: dict[str, Any] = {"sessionId": session_id}
            if authentication is MatrixAuthentication.SCOPED_DOWN_AGENT_TOKEN:
                mint_payload["requestedScopes"] = []
            elif authentication is MatrixAuthentication.APPROVED_AGENT_TOKEN:
                approval = self.client.post(
                    f"/api/0/organizations/{self.org.slug}/agent/approve/",
                    data={"sessionId": session_id, "scopes": ["org:write"]},
                    format="json",
                )
                assert approval.status_code == 200, approval.content

            token = self._mint(**mint_payload).data["token"]
            scopes = set(agent_token.decode_agent_token(token)["scopes"])
            if authentication is MatrixAuthentication.SCOPED_DOWN_AGENT_TOKEN:
                assert not scopes
            elif authentication is MatrixAuthentication.APPROVED_AGENT_TOKEN:
                assert "org:write" in scopes
            else:
                assert "org:write" not in scopes

            client = APIClient()
            responses = {
                "list relocations": client.get(
                    "/api/0/relocations/",
                    HTTP_AUTHORIZATION=f"Bearer {token}",
                ),
                "start relocation": client.post(
                    "/api/0/relocations/",
                    data={},
                    format="json",
                    HTTP_AUTHORIZATION=f"Bearer {token}",
                ),
                "retry relocation": client.post(
                    "/api/0/relocations/00000000-0000-0000-0000-000000000000/retry/",
                    data={},
                    format="json",
                    HTTP_AUTHORIZATION=f"Bearer {token}",
                ),
            }
            with assume_test_silo_mode(SiloMode.CONTROL):
                responses["generate user merge code"] = client.post(
                    "/api/0/auth-v2/user-merge-verification-codes/",
                    data={},
                    format="json",
                    HTTP_AUTHORIZATION=f"Bearer {token}",
                )

        for endpoint, response in responses.items():
            with self.subTest(endpoint=endpoint):
                assert response.status_code == 403, response.content
                assert "insufficient_scope" not in response.get("WWW-Authenticate", "")

    def test_organization_owner_listing_remains_token_org_bound(self) -> None:
        other_org = self.create_organization(owner=self.owner)
        self.login_as(self.owner)

        with self.feature(FLAG):
            token = self._mint(sessionId="s1").data["token"]
            for silo_mode in (SiloMode.CELL, SiloMode.CONTROL):
                with self.subTest(silo_mode=silo_mode.value):
                    with assume_test_silo_mode(silo_mode):
                        response = APIClient().get(
                            "/api/0/organizations/?owner=1",
                            HTTP_AUTHORIZATION=f"Bearer {token}",
                        )

                    assert response.status_code == 200, response.content
                    listed_ids = {int(item["organization"]["id"]) for item in response.data}
                    assert listed_ids == {self.org.id}
                    assert other_org.id not in listed_ids

    def test_project_listings_retain_agent_org_and_member_bounds(self) -> None:
        self.org.flags.allow_joinleave = False
        self.org.save()
        member_team = self.create_team(organization=self.org)
        member_project = self.create_project(organization=self.org, teams=[member_team])
        other_team = self.create_team(organization=self.org)
        self.create_project(organization=self.org, teams=[other_team])

        other_org = self.create_organization()
        cross_org_team = self.create_team(organization=other_org)
        self.create_project(organization=other_org, teams=[cross_org_team])

        member_user = self.create_user()
        self.create_member(
            user=member_user,
            organization=self.org,
            role="member",
            teams=[member_team],
        )
        self.create_member(
            user=member_user,
            organization=other_org,
            role="member",
            teams=[cross_org_team],
        )
        self.login_as(member_user)

        with self.feature(FLAG):
            token = self._mint(sessionId="s1").data["token"]
            client = APIClient()
            responses = {
                "global": client.get(
                    "/api/0/projects/",
                    HTTP_AUTHORIZATION=f"Bearer {token}",
                ),
                "organization": client.get(
                    f"/api/0/organizations/{self.org.slug}/projects/",
                    HTTP_AUTHORIZATION=f"Bearer {token}",
                ),
            }

        for surface, response in responses.items():
            with self.subTest(surface=surface):
                assert response.status_code == 200, response.content
                assert {int(item["id"]) for item in response.data} == {member_project.id}

    def test_owner_agent_project_listing_is_org_bound(self) -> None:
        self.org.flags.allow_joinleave = False
        self.org.save()
        unjoined_team = self.create_team(organization=self.org)
        unjoined_project = self.create_project(organization=self.org, teams=[unjoined_team])

        other_org = self.create_organization(owner=self.owner)
        other_project = self.create_project(organization=other_org)
        self.login_as(self.owner)

        with self.feature(FLAG):
            token = self._mint(sessionId="s1").data["token"]
            response = APIClient().get(
                "/api/0/projects/",
                HTTP_AUTHORIZATION=f"Bearer {token}",
            )

        assert response.status_code == 200, response.content
        listed_ids = {int(item["id"]) for item in response.data}
        assert listed_ids == {unjoined_project.id}
        assert other_project.id not in listed_ids

    def test_end_to_end_read_allowed_write_denied(self) -> None:
        # Mint via session, then use the minted token as a bearer: read passes; an
        # under-scoped write is denied with the RFC 6750 insufficient_scope challenge naming
        # the required scopes, and persists nothing.
        self.login_as(self.owner)
        with self.feature(FLAG):
            token = self._mint(sessionId="s1").data["token"]
            details_url = f"/api/0/organizations/{self.org.slug}/"
            read = self.client.get(details_url, HTTP_AUTHORIZATION=f"Bearer {token}")
            assert read.status_code == 200

            write = self.client.put(
                details_url, data={}, format="json", HTTP_AUTHORIZATION=f"Bearer {token}"
            )
        assert write.status_code == 403
        assert write["WWW-Authenticate"] == 'Bearer error="insufficient_scope", scope="org:write"'
        assert not SeerAgentWriteGrant.objects.filter(organization_id=self.org.id).exists()


@pytest.mark.sentry_metrics
@pytest.mark.seer_agent_token_matrix
@requires_snuba
@override_settings(SEER_API_SHARED_SECRET=SECRET, SENTRY_SELF_HOSTED=False)
class AgentTokenPublicGetMatrixTest(APITestCase, OurLogTestCase):
    """Differential, full-stack authentication coverage for the public API.

    Every row uses a real database user, organization membership, team, and project.
    Session responses validate the fixture and are the oracle for full-authority user
    tokens and ViewerContext. An agent response is compared with a real user token minted
    for the same user with exactly the same scopes. This deliberately treats each
    endpoint's current scope behavior as the contract, without asserting that its scope
    map is correct. The exception is proof-of-user-presence gates, which agent tokens
    intentionally cannot satisfy. Any other difference therefore isolates agent-token
    compatibility or a scope escape rather than a pre-existing endpoint scope problem.
    A zero-scope token exercises explicit mint-time narrowing against every operation.

    Endpoint-specific tests remain responsible for response payload semantics; this
    matrix is the source of truth for authentication and permission outcomes.

    The same fixtures also back ``test_idempotent_replay_*``: every write an endpoint
    lists in ``idempotent_methods`` is sent twice, and the second request must succeed
    without persisting rows, audit log entries, or other events, or queueing tasks.

    Run the complete matrix with ``-m seer_agent_token_matrix``. Use normal pytest
    name filtering for focused iteration (for example, ``-k private_helper``).
    """

    def setUp(self) -> None:
        super().setUp()
        rate_limit_patcher = patch(
            "sentry.middleware.ratelimit.get_rate_limit_value", return_value=None
        )
        rate_limit_patcher.start()
        self.addCleanup(rate_limit_patcher.stop)
        self.owner = self.create_user()
        self.org = self.create_organization(owner=self.owner)
        self.team = self.create_team(organization=self.org)
        self.project = self.create_project(organization=self.org, teams=[self.team])
        self.member = OrganizationMember.objects.get(organization=self.org, user_id=self.owner.id)
        self.create_team_membership(team=self.team, member=self.member)

        # Fixture helpers conventionally read these attributes.
        self.user = self.owner
        self.organization = self.org
        self._matrix_resources: dict[str, Any] = {}
        self.login_as(self.owner)

    def _resource(self, name: str) -> Any:
        if name in self._matrix_resources:
            return self._matrix_resources[name]

        resource: Any
        if name == "dashboard":
            resource = self.create_dashboard(organization=self.org, created_by=self.owner)
        elif name == "org_auth_token":
            with assume_test_silo_mode(SiloMode.CONTROL):
                resource = self.create_org_auth_token(
                    organization_id=self.org.id,
                    name="Permission matrix token",
                    token_hashed=uuid4().hex,
                    token_last_characters="mtrx",
                    scope_list=["org:ci"],
                )
        elif name == "dashboard_revision":
            dashboard = self._resource("dashboard")
            resource = DashboardRevision.objects.create(
                dashboard=dashboard,
                created_by_id=self.owner.id,
                title=dashboard.title,
                snapshot={"title": dashboard.title},
                snapshot_schema_version=DashboardRevision.SNAPSHOT_SCHEMA_VERSION,
            )
        elif name == "custom_inbound_filter":
            resource = CustomInboundFilter.objects.create(
                project=self.project,
                name="Permission matrix filter",
                data_type="all",
                conditions=[{"type": "release", "value": ["1.*"]}],
            )
        elif name == "detector":
            resource = self.create_detector(project=self.project)
        elif name == "mutable_detector":
            resource = self.create_detector(project=self.project, type="metric_issue")
        elif name == "environment":
            resource = self.create_environment(project=self.project, name="production")
        elif name == "uptime_detector":
            resource = self.create_uptime_detector(
                project=self.project,
                env=self._resource("environment"),
                uptime_subscription=self.create_uptime_subscription(subscription_id=uuid4().hex),
            )
        elif name == "event":
            resource = self.store_event(
                data={
                    "event_id": uuid4().hex,
                    "environment": self._resource("environment").name,
                    "exception": {"values": []},
                    "message": "permission matrix event",
                    "platform": "javascript",
                    "timestamp": timezone.now().isoformat(),
                },
                project_id=self.project.id,
            )
        elif name == "event_attachment":
            event = self._resource("event")
            cached_attachment = CachedAttachment(
                name="permission-matrix.txt",
                content_type="text/plain",
                data=b"permission matrix attachment",
            )
            attachment_file = EventAttachment.putfile(self.project.id, cached_attachment)
            assert cached_attachment.name is not None
            resource = EventAttachment.objects.create(
                event_id=event.event_id,
                project_id=self.project.id,
                group_id=event.group_id,
                type=cached_attachment.type,
                name=cached_attachment.name,
                content_type=attachment_file.content_type,
                size=attachment_file.size,
                sha1=attachment_file.sha1,
                blob_path=attachment_file.blob_path,
            )
        elif name == "group":
            resource = self._resource("event").group
        elif name == "suspect_commit":
            group = self._resource("group")
            commit = self.create_commit(project=self.project, repo=self._resource("repository"))
            resource = GroupOwner.objects.create(
                group=group,
                project=self.project,
                organization=self.org,
                type=GroupOwnerType.SUSPECT_COMMIT.value,
                user_id=self.owner.id,
                context={"commitId": commit.id},
            )
        elif name == "group_share":
            group = self._resource("group")
            resource = GroupShare.objects.create(project_id=group.project_id, group=group)
        elif name == "inbox_item":
            group = self.create_group(project=self.project)
            resource = self.create_inbox_item(subject_id=str(group.id))
            self.create_inbox_item_event(
                inbox_item=resource, data={"assignment_source": None, "activity_id": 1}
            )
        elif name == "integration":
            resource = self.create_integration(
                organization=self.org,
                external_id=f"matrix-{uuid4()}",
                provider="example",
                name="Matrix integration",
            )
        elif name == "channel_integration":
            resource = self.create_integration(
                organization=self.org,
                external_id=f"matrix-slack-{uuid4()}",
                provider="slack",
                name="Matrix Slack integration",
            )
        elif name == "codeowners_integration":
            resource = self.create_integration(
                organization=self.org,
                external_id=f"matrix-github-{uuid4()}",
                provider="github",
                name="Matrix GitHub integration",
            )
        elif name == "code_mapping":
            _integration, organization_integration = self.create_provider_integration_for(
                self.org,
                self.owner,
                provider="example",
                external_id=f"matrix-codeowners-{uuid4()}",
                name="Matrix CODEOWNERS integration",
            )
            resource = self.create_code_mapping(
                project=self.project,
                organization_integration=organization_integration,
            )
        elif name == "scm_code_mapping":
            _integration, organization_integration = self.create_provider_integration_for(
                self.org,
                self.owner,
                provider="github",
                external_id=f"matrix-github-{uuid4()}",
                name="Matrix GitHub integration",
            )
            repo = self.create_repo(
                project=self.project,
                name="permission-matrix/repo",
                provider="integrations:github",
                integration_id=_integration.id,
            )
            resource = self.create_code_mapping(
                project=self.project,
                repo=repo,
                organization_integration=organization_integration,
            )
        elif name == "codeowners":
            resource = self.create_codeowners(
                project=self.project,
                code_mapping=self._resource("code_mapping"),
                raw="",
                schema={},
            )
        elif name == "scm_repository":
            integration, _organization_integration = self.create_provider_integration_for(
                self.org,
                self.owner,
                provider="github",
                external_id=f"matrix-github-{uuid4()}",
                name="Matrix GitHub integration",
            )
            resource = self.create_repo(
                project=self.project,
                name="permission-matrix/bulk-repo",
                provider="integrations:github",
                integration_id=integration.id,
                external_id="123",
                url="https://github.com/permission-matrix/bulk-repo",
            )
        elif name == "data_forwarder":
            resource = self.create_data_forwarder(
                organization=self.org,
                provider="segment",
                config={"write_key": "matrix-key"},
            )
        elif name == "flag_log":
            resource = FlagAuditLogModel.objects.create(
                action=ActionEnum.UPDATED.value,
                created_by="permission-matrix@example.com",
                created_by_type=CreatedByTypeEnum.EMAIL.value,
                flag="permission-matrix-flag",
                organization_id=self.org.id,
                provider=PROVIDER_MAP["generic"],
                tags={"environment": "production"},
            )
        elif name == "detector_condition_group":
            resource = self.create_data_condition_group(organization_id=self.org.id)
        elif name == "external_team":
            resource = self.create_external_team(
                team=self.team,
                integration=self._resource("codeowners_integration"),
            )
        elif name == "external_user":
            resource = self.create_external_user(
                user=self.owner,
                organization=self.org,
                integration=self._resource("codeowners_integration"),
                external_name="@permission-matrix",
            )
        elif name == "external_issue":
            with self.feature("organizations:integrations-issue-basic"):
                response = self.client.put(
                    f"/api/0/organizations/{self.org.slug}/issues/"
                    f"{self._resource('group').id}/integrations/"
                    f"{self._resource('integration').id}/",
                    data={"externalIssue": "MATRIX-123"},
                    format="json",
                )
            assert response.status_code == 201, response.content
            resource = response.data
        elif name == "monitor":
            resource = self.create_monitor(project=self.project, organization=self.org)
        elif name == "notification_action":
            resource = self.create_notification_action(
                organization=self.org, projects=[self.project]
            )
        elif name == "preprod_artifact":
            resource = self.create_preprod_artifact(project=self.project)
        elif name == "preprod_snapshot":
            response = self.client.post(
                f"/api/0/projects/{self.org.slug}/{self.project.slug}/preprodartifacts/snapshots/",
                data={
                    "app_id": "com.example.permission-matrix-resource",
                    "images": {
                        "permission-matrix.png": {
                            "content_hash": "permission-matrix-image",
                            "display_name": "Permission Matrix",
                            "width": 100,
                            "height": 100,
                        }
                    },
                },
                format="json",
            )
            assert response.status_code == 200, response.content
            resource = response.data
        elif name == "project_key":
            resource = self.create_project_key(project=self.project)
        elif name == "release":
            resource = self.create_release(project=self.project, user=self.owner)
        elif name == "artifact_bundle":
            resource = self.create_artifact_bundle(self.org, artifact_count=6)
            ProjectArtifactBundle.objects.create(
                organization_id=self.org.id,
                project_id=self.project.id,
                artifact_bundle=resource,
            )
        elif name == "release_file":
            resource = self.create_release_file(
                release_id=self._resource("release").id,
                file=self.create_file(name="matrix.js", type="release.file"),
            )
        elif name == "replay":
            replay_id = uuid4().hex
            self._store_replay(
                mock_replay(
                    timezone.now() - timedelta(seconds=10),
                    self.project.id,
                    replay_id,
                )
            )
            self._store_replay(
                mock_replay_viewed(
                    timezone.now().timestamp(),
                    self.project.id,
                    replay_id,
                    self.owner.id,
                )
            )
            resource = replay_id
        elif name == "trace_log":
            trace_id = uuid4().hex
            log = self.create_ourlog(
                {"trace_id": trace_id}, timestamp=timezone.now() - timedelta(minutes=1)
            )
            response = requests.post(
                settings.SENTRY_SNUBA + EAP_ITEMS_INSERT_ENDPOINT,
                files={"eap_items_0": log.SerializeToString()},
                timeout=30,
            )
            assert response.status_code == 200, response.content
            # EAP stores item IDs little-endian, so they come back reversed.
            resource = {"item_id": log.item_id[::-1].hex(), "trace_id": trace_id}
        elif name == "replay_deletion_job":
            now = timezone.now()
            resource = self.create_replay_deletion_job(
                project=self.project,
                range_start=now - timedelta(days=2),
                range_end=now - timedelta(days=1),
                query="",
                environments=["production"],
                status="in-progress",
            )
        elif name == "replay_recording_segment":
            metadata = RecordingSegmentStorageMeta(
                project_id=self.project.id,
                replay_id=self._resource("replay"),
                segment_id=0,
                retention_days=None,
            )
            FilestoreBlob().set(metadata, b'[{"type": 5, "data": {}}]')
            resource = metadata
        elif name == "repository":
            resource = self.create_repo(project=self.project)
        elif name == "project_repository":
            resource = self.create_project_repository(
                project=self.project, repository=self._resource("repository")
            )
        elif name == "secondary_member":
            secondary_user = self.create_user()
            resource = self.create_member(
                organization=self.org,
                user=secondary_user,
                role="member",
            )
            self.create_team_membership(team=self.team, member=resource)
        elif name == "saved_query":
            with self.feature("organizations:discover-query"):
                response = self.client.post(
                    f"/api/0/organizations/{self.org.slug}/discover/saved/",
                    data={
                        "name": "Permission matrix query",
                        "projects": [self.project.id],
                        "queryDataset": "error-events",
                        "fields": ["title"],
                        "query": "is:unresolved",
                        "version": 2,
                    },
                    format="json",
                )
            assert response.status_code == 201, response.content
            resource = response.data
        elif name == "sentry_app":
            resource = self.create_sentry_app(
                name=f"matrix-{uuid4()}", organization=self.org, published=True
            )
        elif name == "sentry_app_installation":
            resource = self.create_sentry_app_installation(
                organization=self.org,
                slug=self._resource("sentry_app").slug,
                user=self.owner,
            )
        elif name == "platform_external_issue":
            resource = self.create_platform_external_issue(
                group=self._resource("group"),
                service_type="sentry-app",
                display_name="Matrix#1",
                web_url="https://example.com/issues/1",
            )
        elif name == "mutable_sentry_app":
            resource = self.create_sentry_app(
                name=f"matrix-mutable-{uuid4()}",
                organization=self.org,
                published=False,
            )
        elif name == "service_hook":
            resource = self.create_service_hook(
                actor=self.owner, org=self.org, project=self.project
            )
        elif name == "symbol_source":
            resource = {
                "id": "permission-matrix-source",
                "name": "Permission matrix source",
                "layout": {"type": "native"},
                "type": "http",
                "url": "https://symbols.example.com",
                "username": "matrix",
                "password": "matrix-password",
            }
            self.project.update_option("sentry:symbol_sources", json.dumps([resource]))
        elif name == "workflow":
            resource = self.create_workflow(organization=self.org)
        elif name == "notebook":
            resource = self.create_notebook(
                organization=self.org, created_by=self.owner, title="Permission matrix"
            )
        elif name == "notebook_block":
            resource = self.create_notebook_block(
                notebook=self._resource("notebook"), position=0, kind="text"
            )
        elif name == "trace_item_attribute_context":
            resource = TraceItemAttributeContext.objects.create(
                organization=self.org,
                project=self.project,
                attribute_key="permission_matrix_attribute",
                item_type=TraceItemTypes.SPANS,
                attribute_type=TraceItemAttributeTypes.STRING,
                brief="A custom attribute set by the permission matrix test.",
                created_by_id=self.owner.id,
            )
        else:
            raise AssertionError(f"unknown matrix resource {name!r}")

        self._matrix_resources[name] = resource
        return resource

    def _store_replay(self, replay: dict[str, Any]) -> None:
        response = requests.post(
            settings.SENTRY_SNUBA + "/tests/entities/replays/insert",
            json=[replay],
            timeout=30,
        )
        assert response.status_code == 200, response.content

    def _path_value(
        self,
        placeholder: str,
        endpoint: PublicGetEndpoint | PublicMutationEndpoint,
    ) -> str:
        path_template = endpoint.path_template
        if placeholder == "var":
            return "issues"
        if placeholder == "organization_id_or_slug":
            return self.org.slug
        if placeholder == "project_id_or_slug":
            return self.project.slug
        if placeholder == "codeowners_id":
            return str(self._resource("codeowners").id)
        if placeholder == "config_id":
            return str(self._resource("scm_code_mapping").id)
        if placeholder == "team_id_or_slug":
            if endpoint.endpoint_name == "OrganizationSCIMTeamDetails":
                return str(self.team.id)
            return self.team.slug
        if placeholder == "member_id":
            member = (
                self._resource("secondary_member")
                if isinstance(endpoint, PublicMutationEndpoint)
                else self.member
            )
            return str(member.id)
        if placeholder == "attachment_id":
            return str(self._resource("event_attachment").id)
        if placeholder == "user_id":
            return "me"
        if placeholder == "token_id":
            return str(self._resource("org_auth_token").id)
        if placeholder == "dashboard_id":
            return str(self._resource("dashboard").id)
        if placeholder == "revision_id":
            return str(self._resource("dashboard_revision").id)
        if placeholder == "detector_id":
            detector = (
                self._resource("mutable_detector")
                if isinstance(endpoint, PublicMutationEndpoint)
                else self._resource("detector")
            )
            return str(detector.id)
        if placeholder == "environment":
            return str(self._resource("environment").name)
        if placeholder == "issue_id":
            return str(self._resource("group").id)
        if placeholder == "share_id":
            return str(self._resource("group_share").uuid)
        if placeholder == "integration_id":
            if endpoint.endpoint_name == "OrganizationIntegrationChannelValidateEndpoint":
                return str(self._resource("channel_integration").id)
            return str(self._resource("integration").id)
        if placeholder == "data_forwarder_id":
            return str(self._resource("data_forwarder").id)
        if placeholder == "flag_log_id":
            return str(self._resource("flag_log").id)
        if placeholder == "external_team_id":
            return str(self._resource("external_team").id)
        if placeholder == "external_user_id":
            return str(self._resource("external_user").id)
        if placeholder == "monitor_id_or_slug":
            return str(self._resource("monitor").guid)
        if placeholder == "action_id":
            return str(self._resource("notification_action").id)
        if placeholder == "artifact_id":
            return str(self._resource("preprod_artifact").id)
        if placeholder == "key_id":
            return str(self._resource("project_key").public_key)
        if placeholder == "version":
            return str(self._resource("release").version)
        if placeholder == "bundle_id":
            return str(self._resource("artifact_bundle").bundle_id)
        if placeholder == "file_id":
            if endpoint.endpoint_name == "ProjectArtifactBundleFileDetailsEndpoint":
                self._resource("artifact_bundle")
                return base64.urlsafe_b64encode(b"files/_/_/index.js").decode()
            return str(self._resource("release_file").id)
        if placeholder == "repo_id":
            if endpoint.endpoint_name == "ProjectRepoDetailsEndpoint":
                # Without a link to remove the endpoint returns a 404.
                return str(self._resource("project_repository").repository_id)
            return str(self._resource("repository").id)
        if placeholder == "sentry_app_id_or_slug":
            sentry_app = (
                self._resource("mutable_sentry_app")
                if isinstance(endpoint, PublicMutationEndpoint)
                else self._resource("sentry_app")
            )
            return str(sentry_app.id)
        if placeholder == "uuid" and endpoint.endpoint_name in {
            "SentryAppInstallationExternalRequestsEndpoint",
            "SentryAppInstallationExternalIssueActionsEndpoint",
        }:
            return str(self._resource("sentry_app_installation").uuid)
        if (
            placeholder == "external_issue_id"
            and endpoint.endpoint_name == "GroupExternalIssueDetailsEndpoint"
        ):
            return str(self._resource("platform_external_issue").id)
        if placeholder == "hook_id":
            return str(self._resource("service_hook").id)
        if placeholder == "workflow_id":
            return str(self._resource("workflow").id)
        if placeholder == "notebook_id":
            return str(self._resource("notebook").id)
        if placeholder == "block_id":
            return str(self._resource("notebook_block").id)
        if placeholder == "key":
            if endpoint.endpoint_name == "OrganizationTraceItemAttributeContextEndpoint":
                # DELETE returns 404 when there is no context to delete.
                if isinstance(endpoint, PublicMutationEndpoint) and endpoint.method == "DELETE":
                    return self._resource("trace_item_attribute_context").attribute_key
                return "permission_matrix_attribute"
            return "environment"
        if placeholder == "filter_id":
            if endpoint.endpoint_name == "CustomInboundFilterDetailsEndpoint":
                return str(self._resource("custom_inbound_filter").id)
            return "browser-extensions"
        if placeholder == "event_id":
            if endpoint.endpoint_name == "EventFileCommittersEndpoint":
                # Without a suspect commit the endpoint returns a 404.
                self._resource("suspect_commit")
            return str(self._resource("event").event_id)
        if placeholder == "job_id":
            return str(self._resource("replay_deletion_job").id)
        if placeholder == "query_id":
            return str(self._resource("saved_query")["id"])
        if placeholder == "replay_id":
            return str(self._resource("replay"))
        if placeholder == "segment_id":
            self._resource("replay_recording_segment")
            return "0"
        if placeholder == "snapshot_id" and endpoint.endpoint_name in {
            "OrganizationPreprodSnapshotArchiveEndpoint",
            "OrganizationPreprodSnapshotEndpoint",
            "OrganizationPreprodSnapshotImageDetailEndpoint",
        }:
            return str(self._resource("preprod_snapshot")["artifactId"])
        if placeholder == "image_identifier":
            self._resource("preprod_snapshot")
            return "permission-matrix.png"
        if placeholder == "item_id":
            if endpoint.endpoint_name == "OrganizationInboxItemEventsEndpoint":
                return str(self._resource("inbox_item").id)
            return str(self._resource("trace_log")["item_id"])
        if placeholder == "resource_type_name":
            return "User"
        if placeholder == "schema_uri":
            return "urn:ietf:params:scim:schemas:core:2.0:User"

        # These resources live in external storage or require a specialized service.
        # A well-formed nonexistent identifier still exercises authentication, endpoint
        # scopes, URL conversion, and the outer resource permission boundary.
        opaque_values = {
            "conversation_id": uuid4().hex,
            "external_issue_id": "1",
            "profile_id": uuid4().hex,
            "snapshot_id": "1",
            "trace_id": uuid4().hex,
        }
        if placeholder in opaque_values:
            return opaque_values[placeholder]
        raise AssertionError(
            f"{path_template} introduced unsupported path placeholder {placeholder!r}"
        )

    def _path(self, endpoint: PublicGetEndpoint | PublicMutationEndpoint) -> str:
        path = endpoint.path_template
        for placeholder in re.findall(r"{([^}]+)}", path):
            path = path.replace("{" + placeholder + "}", self._path_value(placeholder, endpoint))
        query_params = self._query_params(endpoint)
        if query_params:
            path = f"{path}?{urlencode(query_params, doseq=True)}"
        return path

    def _query_params(self, endpoint: PublicGetEndpoint | PublicMutationEndpoint) -> dict[str, Any]:
        if endpoint.endpoint_name in {
            "OrganizationInboxCountEndpoint",
            "OrganizationInboxIndexEndpoint",
        }:
            return {"id": self._resource("inbox_item").id}
        if (
            endpoint.endpoint_name == "ArtifactBundlesEndpoint"
            and isinstance(endpoint, PublicMutationEndpoint)
            and endpoint.method == "DELETE"
        ):
            return {"bundleId": str(self._resource("artifact_bundle").bundle_id)}
        if endpoint.endpoint_name == "ProjectStacktraceLinkEndpoint":
            return {"file": "src/matrix.py", "platform": "python"}
        if endpoint.endpoint_name == "OrganizationIntegrationChannelValidateEndpoint":
            return {"channel": "permission-matrix"}
        if endpoint.endpoint_name == "DsnLookupEndpoint":
            return {"dsn": self._resource("project_key").dsn_public}
        if endpoint.endpoint_name == "OrganizationEventsEndpoint":
            return {
                "field": ["id", "project"],
                "project": [self.project.id],
                "statsPeriod": "1h",
            }
        if endpoint.endpoint_name == "OrganizationEventsDroppedEndpoint":
            return {
                "dataset": "spans",
                "project": [self.project.id],
                "statsPeriod": "1h",
                "interval": "1h",
            }
        if endpoint.endpoint_name == "OrganizationPreprodLatestBaseSnapshotEndpoint":
            self._resource("preprod_snapshot")
            return {"app_id": "com.example.permission-matrix-resource"}
        if endpoint.endpoint_name == "OrganizationProfilingChunksEndpoint":
            return {
                "profiler_id": uuid4().hex,
                "project": [self.project.id],
                "statsPeriod": "1h",
            }
        if endpoint.endpoint_name == "OrganizationProfilingFlamegraphEndpoint":
            return {"project": [self.project.id], "statsPeriod": "1h"}
        if endpoint.endpoint_name == "ReleaseThresholdStatusIndexEndpoint":
            now = timezone.now()
            return {
                "start": (now - timedelta(hours=1)).isoformat(),
                "end": now.isoformat(),
            }
        if endpoint.endpoint_name == "OrganizationSessionsEndpoint":
            return {
                "field": ["sum(session)"],
                "project": [self.project.id],
                "statsPeriod": "1h",
            }
        if endpoint.endpoint_name in {
            "OrganizationStatsSummaryEndpoint",
            "OrganizationStatsEndpointV2",
        }:
            params: dict[str, Any] = {
                "field": ["sum(quantity)"],
                "project": [self.project.id],
                "statsPeriod": "1h",
                "interval": "1h",
            }
            if endpoint.endpoint_name == "OrganizationStatsEndpointV2":
                params["category"] = "error"
            return params
        if (
            endpoint.endpoint_name == "OrganizationStarredServiceSpansEndpoint"
            and isinstance(endpoint, PublicMutationEndpoint)
            and endpoint.method == "DELETE"
        ):
            return {"service_span": "permission-matrix-span", "project_id": self.project.id}
        if endpoint.endpoint_name == "OrganizationTraceItemAttributesEndpoint":
            return {"dataset": "spans", "project": [self.project.id]}
        if endpoint.endpoint_name == "OrganizationTraceItemAttributeDetailsEndpoint":
            # `message` is always listed for logs, so it is found without stored logs.
            return {
                "attributeName": "message",
                "attributeType": "string",
                "dataset": "logs",
                "project": [self.project.id],
            }
        if (
            endpoint.endpoint_name == "OrganizationTraceItemAttributeContextEndpoint"
            and isinstance(endpoint, PublicMutationEndpoint)
            and endpoint.method == "DELETE"
        ):
            return {"dataset": "spans", "attributeType": "string", "project": self.project.id}
        if endpoint.endpoint_name == "OrganizationTraceItemAttributeContextEndpoint":
            return {"project": self.project.id}
        if endpoint.endpoint_name == "OrganizationOpenPeriodsEndpoint":
            return {"groupId": self._resource("group").id}
        if endpoint.endpoint_name == "OrganizationGroupIndexStatsEndpoint":
            return {"groups": [self._resource("group").id]}
        if endpoint.endpoint_name == "OrganizationMonitorIndexStatsEndpoint":
            return {"monitor": [str(self._resource("monitor").guid)]}
        if endpoint.endpoint_name == "OrganizationUptimeStatsEndpoint":
            return {"uptimeDetectorId": [self._resource("uptime_detector").id]}
        if endpoint.endpoint_name == "OrganizationTraceLogsEndpoint":
            return {"traceId": uuid4().hex, "statsPeriod": "1h"}
        if endpoint.endpoint_name == "ProjectTraceItemDetailsEndpoint":
            return {"item_type": "logs", "trace_id": self._resource("trace_log")["trace_id"]}
        if endpoint.endpoint_name == "OrganizationTraceItemStatsEndpoint":
            return {
                "statsType": ["attributeDistributions"],
                "itemType": "spans",
                "project": [self.project.id],
            }
        if endpoint.endpoint_name == "OrganizationDetectorIndexEndpoint" and isinstance(
            endpoint, PublicMutationEndpoint
        ):
            return {"id": [self._resource("mutable_detector").id]}
        if endpoint.endpoint_name == "OrganizationWorkflowIndexEndpoint" and isinstance(
            endpoint, PublicMutationEndpoint
        ):
            return {"id": [self._resource("workflow").id]}
        if (
            endpoint.endpoint_name == "GroupIntegrationDetailsEndpoint"
            and isinstance(endpoint, PublicMutationEndpoint)
            and endpoint.method == "DELETE"
        ):
            return {"externalIssue": self._resource("external_issue")["id"]}
        if endpoint.endpoint_name == "GroupIntegrationDetailsEndpoint":
            return {"action": "link"}
        if endpoint.endpoint_name == "SentryAppInstallationExternalRequestsEndpoint":
            return {"uri": "/options", "projectId": self.project.id}
        if (
            endpoint.endpoint_name == "ProjectSymbolSourcesEndpoint"
            and isinstance(endpoint, PublicMutationEndpoint)
            and endpoint.method in {"DELETE", "PUT"}
        ):
            return {"id": self._resource("symbol_source")["id"]}
        if endpoint.endpoint_name == "ProjectPreprodBuildDistributionLatestEndpoint":
            return {"appId": "com.example.matrix", "platform": "apple"}
        return {}

    def _feature_flags(
        self, endpoint: PublicGetEndpoint | PublicMutationEndpoint
    ) -> dict[str, bool]:
        flags = {FLAG: True}
        endpoint_flags = {
            "CustomInboundFilterDetailsEndpoint": "organizations:inbound-filters-v2",
            "CustomInboundFiltersEndpoint": "organizations:inbound-filters-v2",
            "DataForwardingDetailsEndpoint": "organizations:data-forwarding",
            "DataForwardingIndexEndpoint": "organizations:data-forwarding",
            "DiscoverSavedQueryDetailEndpoint": "organizations:discover-query",
            "DiscoverSavedQueriesEndpoint": "organizations:discover-query",
            "ExploreSavedQueriesEndpoint": "organizations:visibility-explore-view",
            "ExternalTeamDetailsEndpoint": "organizations:integrations-codeowners",
            "ExternalTeamEndpoint": "organizations:integrations-codeowners",
            "ExternalUserDetailsEndpoint": "organizations:integrations-codeowners",
            "ExternalUserEndpoint": "organizations:integrations-codeowners",
            "EventAttachmentDetailsEndpoint": "organizations:event-attachments",
            "GroupIntegrationDetailsEndpoint": "organizations:integrations-issue-basic",
            "OrganizationEventsEndpoint": "organizations:discover-basic",
            "OrganizationGroupSearchViewsEndpoint": "organizations:issue-views",
            "OrganizationProfilingChunksEndpoint": "organizations:continuous-profiling",
            "OrganizationProfilingFlamegraphEndpoint": "organizations:profiling",
            "OrganizationStarredServiceSpansEndpoint": "organizations:insights-modules-use-eap",
            "OrganizationTimeseriesAnnotationEndpoint": "organizations:timeseries-annotations",
            "OrganizationTraceItemAttributeContextEndpoint": "organizations:visibility-explore-view",
            "OrganizationTraceItemAttributesEndpoint": "organizations:visibility-explore-view",
            "OrganizationTraceItemMetricsEndpoint": "organizations:visibility-explore-view",
            "ProjectProfilingProfileEndpoint": "organizations:profiling",
            "ProjectCodeOwnersDetailsEndpoint": "organizations:integrations-codeowners",
            "ProjectCodeOwnersEndpoint": "organizations:integrations-codeowners",
        }
        if feature := endpoint_flags.get(endpoint.endpoint_name):
            flags[feature] = True
        if endpoint.endpoint_name == "OrganizationProjectDetectorIndexEndpoint":
            flags.update(METRIC_SUBSCRIPTION_FEATURE_FLAGS)
        if endpoint.endpoint_name.startswith("CustomInboundFilter"):
            flags["projects:custom-inbound-filters"] = True
        if "Replay" in endpoint.endpoint_name:
            flags["organizations:session-replay"] = True
        if endpoint.endpoint_name.startswith("OrganizationInbox"):
            flags["organizations:universal-inbox"] = True
        if endpoint.endpoint_name.startswith("OrganizationNotebook"):
            flags[NOTEBOOKS_FEATURE] = True
        if endpoint.endpoint_name == "OrganizationTraceItemAttributeDetailsEndpoint":
            flags["organizations:attribute-management"] = True
            flags["organizations:ourlogs-enabled"] = True
        return flags

    def _mint_agent_token(
        self,
        *,
        approved_scopes: frozenset[str] = frozenset(),
        requested_scopes: frozenset[str] | None = None,
    ) -> str:
        if approved_scopes:
            approval = self.client.post(
                f"/api/0/organizations/{self.org.slug}/agent/approve/",
                data={
                    "sessionId": "permission-matrix",
                    "scopes": sorted(approved_scopes),
                },
                format="json",
            )
            assert approval.status_code == 200, approval.content
            assert approved_scopes <= set(approval.data["scopes"]), approval.data
        payload: dict[str, Any] = {"sessionId": "permission-matrix"}
        if requested_scopes is not None:
            payload["requestedScopes"] = sorted(requested_scopes)
        response = self.client.post(
            f"/api/0/organizations/{self.org.slug}/agent/token/",
            data=payload,
            format="json",
        )
        assert response.status_code == 200, response.content
        assert approved_scopes <= set(response.data["scopes"]), response.data
        if requested_scopes is not None:
            assert set(response.data["scopes"]) <= requested_scopes, response.data
        token = response.data["token"]
        assert isinstance(token, str)
        return token

    @staticmethod
    def _listed_ids(response: Response, *, nested_organization: bool = False) -> set[int]:
        assert response.status_code == 200, response.content
        if nested_organization:
            return {int(item["organization"]["id"]) for item in response.data}
        return {int(item["id"]) for item in response.data}

    def test_agent_organization_index_is_bound_to_minted_organization(self) -> None:
        """An identity-compatible agent must not turn an org-bound token into a user list.

        ``owner=1`` deliberately exercises the account-close branch, which otherwise
        reads all ownerships from the compatibility user before applying token bounds.
        Both cell and control implementations must retain the minted organization cap.
        """
        other_org = self.create_organization(owner=self.owner)
        with self.feature(FLAG):
            bearer = self._mint_agent_token()
            for silo_mode in (SiloMode.CELL, SiloMode.CONTROL):
                for owner_only in (False, True):
                    with self.subTest(silo_mode=silo_mode.value, owner_only=owner_only):
                        path = "/api/0/organizations/"
                        if owner_only:
                            path += "?owner=1"
                        with assume_test_silo_mode(silo_mode):
                            response = APIClient().get(
                                path,
                                HTTP_AUTHORIZATION=f"Bearer {bearer}",
                            )

                        listed_ids = self._listed_ids(response, nested_organization=owner_only)
                        assert listed_ids == {self.org.id}
                        assert other_org.id not in listed_ids

    def test_revoked_member_invalidates_minted_token(self) -> None:
        with self.feature(FLAG):
            bearer = self._mint_agent_token()
            self.member.delete()

            for silo_mode in (SiloMode.CELL, SiloMode.CONTROL):
                with self.subTest(silo_mode=silo_mode.value):
                    with assume_test_silo_mode(silo_mode):
                        response = APIClient().get(
                            "/api/0/organizations/",
                            HTTP_AUTHORIZATION=f"Bearer {bearer}",
                        )

                    assert response.status_code == 401, response.content

    def test_agent_project_indexes_retain_org_and_member_project_bounds(self) -> None:
        """List endpoints must intersect compatibility identity with credential authority."""
        self.org.flags.allow_joinleave = False
        self.org.save()

        inaccessible_team = self.create_team(organization=self.org)
        inaccessible_project = self.create_project(
            organization=self.org,
            teams=[inaccessible_team],
        )

        other_org = self.create_organization()
        other_team = self.create_team(organization=other_org)
        other_project = self.create_project(organization=other_org, teams=[other_team])

        limited_user = self.create_user()
        self.create_member(
            user=limited_user,
            organization=self.org,
            role="member",
            teams=[self.team],
        )
        self.create_member(
            user=limited_user,
            organization=other_org,
            role="member",
            teams=[other_team],
        )
        self.login_as(limited_user)

        with self.feature(FLAG):
            bearer = self._mint_agent_token()
            client = APIClient()
            global_response = client.get(
                "/api/0/projects/",
                HTTP_AUTHORIZATION=f"Bearer {bearer}",
            )
            organization_response = client.get(
                f"/api/0/organizations/{self.org.slug}/projects/",
                HTTP_AUTHORIZATION=f"Bearer {bearer}",
            )
            cross_org_response = client.get(
                f"/api/0/organizations/{other_org.slug}/projects/",
                HTTP_AUTHORIZATION=f"Bearer {bearer}",
            )

        expected_ids = {self.project.id}
        global_ids = self._listed_ids(global_response)
        organization_ids = self._listed_ids(organization_response)
        with self.subTest(surface="global_project_index"):
            assert global_ids == expected_ids
            assert other_project.id not in global_ids
        with self.subTest(surface="organization_project_index"):
            assert organization_ids == expected_ids
            assert inaccessible_project.id not in organization_ids
        assert cross_org_response.status_code == 403, cross_org_response.content

    def _assert_global_role_agent_resource_breadth(self, role: str) -> None:
        self.org.flags.allow_joinleave = False
        self.org.save()
        unjoined_team = self.create_team(organization=self.org)
        unjoined_project = self.create_project(
            organization=self.org,
            teams=[unjoined_team],
        )

        other_org = self.create_organization()
        other_team = self.create_team(organization=other_org)
        other_project = self.create_project(organization=other_org, teams=[other_team])

        global_user = self.create_user()
        self.create_member(user=global_user, organization=self.org, role=role)
        self.create_member(user=global_user, organization=other_org, role=role)
        self.login_as(global_user)

        with self.feature(FLAG):
            bearer = self._mint_agent_token()
            client = APIClient()
            global_projects_response = client.get(
                "/api/0/projects/",
                HTTP_AUTHORIZATION=f"Bearer {bearer}",
            )
            organization_projects_response = client.get(
                f"/api/0/organizations/{self.org.slug}/projects/",
                HTTP_AUTHORIZATION=f"Bearer {bearer}",
            )
            project_response = client.get(
                f"/api/0/projects/{self.org.slug}/{unjoined_project.slug}/",
                HTTP_AUTHORIZATION=f"Bearer {bearer}",
            )
            team_response = client.get(
                f"/api/0/teams/{self.org.slug}/{unjoined_team.slug}/",
                HTTP_AUTHORIZATION=f"Bearer {bearer}",
            )
            cross_org_response = client.get(
                f"/api/0/projects/{other_org.slug}/{other_project.slug}/",
                HTTP_AUTHORIZATION=f"Bearer {bearer}",
            )

        expected_project_ids = {self.project.id, unjoined_project.id}
        assert self._listed_ids(global_projects_response) == expected_project_ids
        assert self._listed_ids(organization_projects_response) == expected_project_ids
        assert other_project.id not in self._listed_ids(global_projects_response)
        assert project_response.status_code == 200, project_response.content
        assert int(project_response.data["id"]) == unjoined_project.id
        assert team_response.status_code == 200, team_response.content
        assert int(team_response.data["id"]) == unjoined_team.id
        assert cross_org_response.status_code == 403, cross_org_response.content

    def test_manager_agent_inherits_org_wide_resource_access(self) -> None:
        self._assert_global_role_agent_resource_breadth("manager")

    def test_owner_agent_inherits_org_wide_resource_access(self) -> None:
        self._assert_global_role_agent_resource_breadth("owner")

    def _mutation_payload(self, endpoint: PublicMutationEndpoint) -> dict[str, Any]:
        key = (endpoint.endpoint_name, endpoint.method)
        if key == ("SentryAppInstallationExternalIssueActionsEndpoint", "POST"):
            return {"groupId": self._resource("group").id, "action": "link", "uri": "/link"}
        if key == ("ProjectUserReportsEndpoint", "POST"):
            return {
                "event_id": self._resource("event").event_id,
                "name": "Permission Matrix",
                "email": "matrix@example.com",
                "comments": "Permission matrix feedback",
            }
        payloads: dict[tuple[str, str], dict[str, Any]] = {
            ("CustomInboundFilterDetailsEndpoint", "PUT"): {
                "name": "Updated permission matrix filter",
                "dataType": "error",
                "conditions": [
                    {"type": "error_message", "operator": "glob", "value": ["TypeError*"]}
                ],
            },
            ("OrganizationAuthTokensEndpoint", "POST"): {"name": "Permission matrix token"},
            ("CustomInboundFiltersEndpoint", "POST"): {
                "name": "Permission matrix new filter",
                "dataType": "all",
                "conditions": [{"type": "release", "operator": "glob", "value": ["2.*"]}],
            },
            ("DataForwardingDetailsEndpoint", "PUT"): {
                "provider": "segment",
                "config": {"write_key": "updated-matrix-key"},
                "project_ids": [self.project.id],
            },
            ("DataForwardingIndexEndpoint", "POST"): {
                "provider": "sqs",
                "config": {
                    "queue_url": "https://sqs.us-east-1.amazonaws.com/123456789012/matrix",
                    "region": "us-east-1",
                    "access_key": "matrix-access-key",
                    "secret_key": "matrix-secret-key",
                },
                "project_ids": [],
            },
            ("DiscoverSavedQueriesEndpoint", "POST"): {
                "name": "Permission matrix query mutation",
                "projects": [self.project.id],
                "queryDataset": "error-events",
                "fields": ["title"],
                "query": "is:unresolved",
                "version": 2,
            },
            ("ExploreSavedQueriesEndpoint", "POST"): {
                "name": "Permission matrix explore query",
                "projects": [self.project.id],
                "query": [{"fields": ["span.op"], "mode": "samples", "query": ""}],
                "range": "24h",
            },
            ("DiscoverSavedQueryDetailEndpoint", "PUT"): {
                "name": "Updated permission matrix query",
                "projects": [self.project.id],
                "queryDataset": "error-events",
                "fields": ["title"],
                "query": "is:resolved",
                "version": 2,
            },
            ("ExternalTeamDetailsEndpoint", "PUT"): {"externalName": "@permission-matrix-updated"},
            ("ExternalTeamEndpoint", "POST"): {
                "externalName": "@permission-matrix-new",
                "provider": "github",
                "integrationId": self._resource("codeowners_integration").id,
            },
            ("ExternalUserDetailsEndpoint", "PUT"): {"externalName": "@permission-matrix-updated"},
            ("ExternalUserEndpoint", "POST"): {
                "externalName": "@permission-matrix-new",
                "provider": "github",
                "userId": self.owner.id,
                "integrationId": self._resource("codeowners_integration").id,
            },
            ("OrganizationDashboardDetailsEndpoint", "PUT"): {
                "title": "Updated permission matrix dashboard"
            },
            # No chunks makes this a status poll, so no assemble task is started.
            ("OrganizationArtifactBundleAssembleEndpoint", "POST"): {
                "checksum": "a" * 40,
                "chunks": [],
                "projects": [self.project.slug],
            },
            ("OrganizationDashboardsEndpoint", "POST"): {
                "title": "Permission matrix dashboard mutation"
            },
            ("OrganizationDetailsEndpoint", "PUT"): {"name": self.org.name},
            ("OrganizationCodeMappingDetailsEndpoint", "PUT"): {
                "repositoryId": self._resource("scm_code_mapping").project_repository.repository_id,
                "projectId": self.project.id,
                "stackRoot": "/app/",
                "sourceRoot": "src/",
                "defaultBranch": "main",
            },
            ("OrganizationCodeMappingsBulkEndpoint", "POST"): {
                "project": self.project.slug,
                "repository": self._resource("scm_repository").name,
                "provider": "github",
                "defaultBranch": "main",
                "mappings": [{"stackRoot": "/app/", "sourceRoot": "src/"}],
            },
            ("OrganizationCodeMappingsEndpoint", "POST"): {
                "integrationId": self._resource(
                    "scm_code_mapping"
                ).project_repository.repository.integration_id,
                "repositoryId": self._resource("scm_code_mapping").project_repository.repository_id,
                "projectId": self.project.id,
                "stackRoot": "/new-app/",
                "sourceRoot": "src/new/",
                "defaultBranch": "main",
            },
            ("OrganizationDetectorIndexEndpoint", "PUT"): {"enabled": False},
            ("OrganizationGroupSearchViewsEndpoint", "POST"): {
                "name": "Permission Matrix Issue View",
                "query": "is:unresolved",
                "querySort": "date",
                "projects": [self.project.id],
                "environments": [],
                "timeFilters": {"period": "14d"},
            },
            ("OrganizationInboxIndexEndpoint", "PUT"): {"isRead": True},
            ("OrganizationReleaseFileDetailsEndpoint", "PUT"): {"name": "updated-matrix.js"},
            ("OrganizationRepositorySettingsEndpoint", "PUT"): {
                "repositoryIds": [self._resource("scm_repository").id],
                "enabledCodeReview": True,
            },
            ("OrganizationStarredServiceSpansEndpoint", "POST"): {
                "service_span": "permission-matrix-span",
                "project_id": self.project.id,
            },
            ("OrganizationTraceItemAttributeContextEndpoint", "PUT"): {
                "dataset": "spans",
                "attributeType": "string",
                "brief": "A custom attribute set by the permission matrix test.",
            },
            ("ProjectReleaseFileDetailsEndpoint", "PUT"): {"name": "updated-matrix.js"},
            ("ProjectReleaseFilesEndpoint", "POST"): {
                "name": "https://example.com/permission-matrix.js"
            },
            ("ProjectCodeOwnersEndpoint", "POST"): {
                "raw": f"src/* {self.owner.email}",
                "codeMappingId": str(self._resource("code_mapping").id),
            },
            ("ProjectCodeOwnersDetailsEndpoint", "PUT"): {
                "raw": f"tests/* {self.owner.email}",
            },
            ("GroupIntegrationDetailsEndpoint", "POST"): {"assignee": "matrix@example.com"},
            ("GroupIntegrationDetailsEndpoint", "PUT"): {"externalIssue": "MATRIX-456"},
            ("GroupNotesEndpoint", "POST"): {"text": "Permission matrix comment"},
            ("OrganizationMemberDetailsEndpoint", "PUT"): {"role": "manager"},
            ("OrganizationMemberIndexEndpoint", "POST"): {
                "email": f"matrix-{uuid4()}@example.com",
                "role": "member",
            },
            ("OrganizationProjectsEndpoint", "POST"): {
                "name": "Permission Matrix Project",
                "team": self.team.slug,
            },
            ("OrganizationProjectDetectorIndexEndpoint", "POST"): {
                "name": "Permission Matrix Detector",
                "type": "metric_issue",
                "dataSources": [
                    {
                        "queryType": SnubaQuery.Type.ERROR.value,
                        "dataset": Dataset.Events.name.lower(),
                        "query": "",
                        "aggregate": "count()",
                        "timeWindow": 3600,
                        "environment": self._resource("environment").name,
                        "eventTypes": [SnubaQueryEventType.EventType.ERROR.name.lower()],
                    }
                ],
                "conditionGroup": {
                    "id": self._resource("detector_condition_group").id,
                    "organizationId": self.org.id,
                    "logicType": self._resource("detector_condition_group").logic_type,
                    "conditions": [
                        {
                            "type": Condition.GREATER,
                            "comparison": 100,
                            "conditionResult": DetectorPriorityLevel.HIGH,
                            "conditionGroupId": self._resource("detector_condition_group").id,
                        },
                        {
                            "type": Condition.LESS_OR_EQUAL,
                            "comparison": 100,
                            "conditionResult": DetectorPriorityLevel.OK,
                            "conditionGroupId": self._resource("detector_condition_group").id,
                        },
                    ],
                },
                "config": {"detectionType": AlertRuleDetectionType.STATIC.value},
                "workflowIds": [self._resource("workflow").id],
            },
            ("OrganizationNotebookIndexEndpoint", "POST"): {
                "title": "Permission matrix investigation",
                "projectIds": [self.project.id],
            },
            ("OrganizationNotebookBlockIndexEndpoint", "POST"): {
                "notebookVersion": self._resource("notebook").version,
                "kind": "text",
                "content": "Permission matrix block",
            },
            ("OrganizationNotebookBlockOrderEndpoint", "PUT"): {
                "notebookVersion": self._resource("notebook").version,
                "blockIds": [self._resource("notebook_block").id],
            },
            ("OrganizationNotebookBlockDetailsEndpoint", "PUT"): {
                "notebookVersion": self._resource("notebook").version,
                "version": self._resource("notebook_block").version,
                "content": "Updated permission matrix block",
            },
            ("OrganizationNotebookBlockDetailsEndpoint", "DELETE"): {
                "notebookVersion": self._resource("notebook").version,
                "version": self._resource("notebook_block").version,
            },
            ("OrganizationMonitorIndexEndpoint", "POST"): {
                "project": self.project.slug,
                "name": "Permission Matrix Monitor",
                "type": "cron_job",
                "config": {"schedule_type": "crontab", "schedule": "@daily"},
            },
            ("NotificationActionsIndexEndpoint", "POST"): {
                "serviceType": "email",
                "triggerType": "audit-log",
                "targetType": "specific",
                "targetDisplay": "Permission matrix",
                "targetIdentifier": self.owner.email,
                "projects": [self.project.slug],
            },
            ("NotificationActionsDetailsEndpoint", "PUT"): {
                "serviceType": "email",
                "triggerType": "audit-log",
                "targetType": "specific",
                "targetDisplay": "Permission matrix",
                "targetIdentifier": self.owner.email,
            },
            ("OrganizationReleasesEndpoint", "POST"): {
                "version": f"matrix-release-{uuid4()}",
                "projects": [self.project.slug],
            },
            ("OrganizationReleaseDetailsEndpoint", "PUT"): {"ref": "permission-matrix-ref"},
            ("OrganizationReleaseFilesEndpoint", "POST"): {
                "name": "https://example.com/permission-matrix.js"
            },
            ("ReleaseDeploysEndpoint", "POST"): {"environment": "production"},
            ("OrganizationTeamsEndpoint", "POST"): {"name": "Permission Matrix Team"},
            ("OrganizationWorkflowIndexEndpoint", "POST"): {
                "name": "Permission Matrix Workflow",
                "enabled": True,
                "config": {},
                "triggers": {"logicType": "any", "conditions": []},
                "actionFilters": [],
            },
            ("OrganizationWorkflowIndexEndpoint", "PUT"): {"enabled": False},
            ("OrganizationWorkflowDetailsEndpoint", "PUT"): {
                "name": "Updated Permission Matrix Workflow",
                "enabled": True,
                "config": {},
                "triggers": {"logicType": "any", "conditions": []},
                "actionFilters": [],
            },
            ("ProjectDetailsEndpoint", "PUT"): {"name": self.project.name},
            ("ProjectEnvironmentDetailsEndpoint", "PUT"): {"name": "production-renamed"},
            ("ProjectEnvironmentsEndpoint", "PUT"): {
                "environmentNames": [self._resource("environment").name],
                "isHidden": True,
            },
            ("ProjectFilterDetailsEndpoint", "PUT"): {"active": True},
            ("ProjectKeyDetailsEndpoint", "PUT"): {"name": "Permission matrix key"},
            ("ProjectKeysEndpoint", "POST"): {"name": "Permission matrix key"},
            ("ProjectOwnershipEndpoint", "PUT"): {"raw": f"* {self.owner.email}"},
            # No chunks makes this a status poll, so no build is created.
            ("ProjectPreprodArtifactAssembleEndpoint", "POST"): {
                "checksum": "a" * 40,
                "chunks": [],
            },
            ("OrganizationPreprodArtifactApproveEndpoint", "POST"): {"feature_type": "snapshots"},
            ("ProjectPreprodSizeAnalysisSkipStatusCheckEndpoint", "POST"): {
                "sha": "a" * 40,
                "repository": "owner/not-integrated",
                "provider": "github",
            },
            ("ProjectPreprodSnapshotSkipStatusCheckEndpoint", "POST"): {
                "sha": "a" * 40,
                "repository": "owner/not-integrated",
                "provider": "github",
            },
            ("ProjectPreprodSnapshotEndpoint", "POST"): {
                "app_id": "com.example.permission-matrix",
                "images": {},
            },
            ("ProjectReplayDeletionJobsIndexEndpoint", "POST"): {
                "data": {
                    "rangeStart": (timezone.now() - timedelta(days=2)).isoformat(),
                    "rangeEnd": (timezone.now() - timedelta(days=1)).isoformat(),
                    "environments": ["production"],
                    "query": "",
                }
            },
            ("ProjectRepoEndpoint", "POST"): {"repositoryId": self._resource("repository").id},
            ("ProjectSeerReposEndpoint", "POST"): {
                "repos": [{"repositoryId": self._resource("scm_repository").id}],
            },
            ("ProjectSeerReposEndpoint", "PUT"): {
                "repos": [{"repositoryId": self._resource("scm_repository").id}],
            },
            ("ProjectSymbolSourcesEndpoint", "POST"): {
                "name": "Permission matrix new source",
                "layout": {"type": "native"},
                "type": "http",
                "url": "https://new-symbols.example.com",
            },
            ("ProjectSymbolSourcesEndpoint", "PUT"): {
                **self._resource("symbol_source"),
                "name": "Updated permission matrix source",
            },
            ("TeamDetailsEndpoint", "PUT"): {"name": self.team.name},
            ("TeamProjectsEndpoint", "POST"): {"name": "Permission Matrix Team Project"},
        }
        return payloads.get(key, {})

    def _create_matrix_service_account(self) -> None:
        # Before any control-silo override, so the cell replica is written.
        service_account = self.create_service_account(
            organization=self.org,
            name="permission-matrix",
            scope_list=sorted(SERVICE_ACCOUNT_SCOPES),
            all_projects=True,
        )
        self._service_account_context = encode_viewer_context(
            ViewerContext(
                actor=Actor(type=ActorType.SERVICE_ACCOUNT, actor_id=service_account.id),
                organization_id=self.org.id,
                project_id=self.project.id,
            ),
            key=SECRET,
        )
        self._service_account_token = generate_service_account_token(
            self.org.slug, "https://test-region.sentry.io"
        )
        stored = stored_token_fields(self._service_account_token)
        with assume_test_silo_mode(SiloMode.CONTROL), outbox_runner():
            ServiceAccountToken.objects.create(
                service_account=service_account,
                organization_id=self.org.id,
                name="permission-matrix",
                token_hashed=stored.token_hashed,
                token_last_characters=stored.token_last_characters,
                scope_list=sorted(SERVICE_ACCOUNT_SCOPES),
                created_by=self.owner,
            )

    def _assert_service_account_outcome(
        self,
        endpoint: PublicGetEndpoint | PublicMutationEndpoint,
        authentication: MatrixAuthentication,
        authorization_oracle: Response,
        response: Response,
    ) -> None:
        if endpoint.test_id in SERVICE_ACCOUNT_USER_REQUIRED or (
            authentication is MatrixAuthentication.SERVICE_ACCOUNT_TOKEN
            and endpoint.test_id in SERVICE_ACCOUNT_TOKEN_USER_REQUIRED
        ):
            assert response.status_code == 403, (endpoint.path_template, response.content)
            assert json.loads(response.content)["detail"]["code"] == "user-required"
            return
        matches_oracle = response.status_code == authorization_oracle.status_code and (
            authorization_oracle.status_code < 400
            or response.content == authorization_oracle.content
        )
        assert matches_oracle, (
            endpoint.path_template,
            authorization_oracle.content,
            response.content,
        )

    def _assert_service_account_user_global_get(
        self, endpoint: PublicGetEndpoint, authentication: MatrixAuthentication
    ) -> None:
        self._create_matrix_service_account()
        assert endpoint.silo_mode is not None
        with assume_test_silo_mode(endpoint.silo_mode):
            session_response = self.client.get(endpoint.path_template)
            response = self._request(endpoint.path_template, authentication)

        assert session_response.status_code == 200, session_response.content
        if endpoint.endpoint_name in SERVICE_ACCOUNT_SELF_ENDPOINT_NAMES:
            assert response.status_code == 200, response.content
            assert response.data["kind"] == "service_account"
        else:
            assert response.status_code in {401, 403}, response.content

    def _user_token(self, scopes: frozenset[str] | None = None) -> str:
        with assume_test_silo_mode(SiloMode.CONTROL):
            token = self.create_user_auth_token(
                user=self.owner,
                scope_list=sorted(settings.SENTRY_SCOPES if scopes is None else scopes),
            )
        return token.plaintext_token

    def _request(
        self,
        path: str,
        authentication: MatrixAuthentication,
        *,
        agent_bearer: str | None = None,
        user_token_scopes: frozenset[str] | None = None,
    ) -> Response:
        if authentication is MatrixAuthentication.SESSION:
            session_response: Response = self.client.get(path)
            return session_response

        client = APIClient()
        if authentication is MatrixAuthentication.USER_TOKEN:
            user_token_response: Response = client.get(
                path,
                HTTP_AUTHORIZATION=f"Bearer {self._user_token(user_token_scopes)}",
            )
            return user_token_response
        if authentication is MatrixAuthentication.VIEWER_CONTEXT:
            viewer_context = encode_viewer_context(
                ViewerContext(
                    actor=Actor(type=ActorType.USER, actor_id=self.owner.id),
                    organization_id=self.org.id,
                    project_id=self.project.id,
                ),
                key=SECRET,
            )
            viewer_response: Response = client.get(path, HTTP_X_VIEWER_CONTEXT=viewer_context)
            return viewer_response
        if authentication is MatrixAuthentication.SERVICE_ACCOUNT_VIEWER_CONTEXT:
            service_account_response: Response = client.get(
                path, HTTP_X_VIEWER_CONTEXT=self._service_account_context
            )
            return service_account_response
        if authentication is MatrixAuthentication.SERVICE_ACCOUNT_TOKEN:
            service_account_token_response: Response = client.get(
                path, HTTP_AUTHORIZATION=f"Bearer {self._service_account_token}"
            )
            return service_account_token_response
        if authentication in {
            MatrixAuthentication.AGENT_TOKEN,
            MatrixAuthentication.SCOPED_DOWN_AGENT_TOKEN,
        }:
            assert agent_bearer is not None
            agent_response: Response = client.get(path, HTTP_AUTHORIZATION=f"Bearer {agent_bearer}")
            return agent_response
        raise AssertionError(f"unsupported authentication {authentication}")

    def _mutation_request(
        self,
        endpoint: PublicMutationEndpoint,
        path: str,
        payload: dict[str, Any],
        authentication: MatrixAuthentication,
        *,
        agent_bearer: str | None = None,
        user_token_scopes: frozenset[str] | None = None,
    ) -> Response:
        client = self.client if authentication is MatrixAuthentication.SESSION else APIClient()
        headers: dict[str, str] = {}
        if authentication is MatrixAuthentication.USER_TOKEN:
            headers["HTTP_AUTHORIZATION"] = f"Bearer {self._user_token(user_token_scopes)}"
        elif authentication is MatrixAuthentication.VIEWER_CONTEXT:
            headers["HTTP_X_VIEWER_CONTEXT"] = encode_viewer_context(
                ViewerContext(
                    actor=Actor(type=ActorType.USER, actor_id=self.owner.id),
                    organization_id=self.org.id,
                    project_id=self.project.id,
                ),
                key=SECRET,
            )
        elif authentication is MatrixAuthentication.SERVICE_ACCOUNT_VIEWER_CONTEXT:
            headers["HTTP_X_VIEWER_CONTEXT"] = self._service_account_context
        elif authentication is MatrixAuthentication.SERVICE_ACCOUNT_TOKEN:
            headers["HTTP_AUTHORIZATION"] = f"Bearer {self._service_account_token}"
        elif authentication in {
            MatrixAuthentication.AGENT_TOKEN,
            MatrixAuthentication.SCOPED_DOWN_AGENT_TOKEN,
            MatrixAuthentication.APPROVED_AGENT_TOKEN,
        }:
            assert agent_bearer is not None
            headers["HTTP_AUTHORIZATION"] = f"Bearer {agent_bearer}"

        request_method = getattr(client, endpoint.method.lower())
        request_payload = payload
        request_format = "json"
        if endpoint.endpoint_name in {
            "OrganizationReleaseFilesEndpoint",
            "ProjectReleaseFilesEndpoint",
        }:
            request_payload = {
                **payload,
                "file": SimpleUploadedFile(
                    "permission-matrix.js",
                    b"function permissionMatrix() {}",
                    content_type="application/javascript",
                ),
            }
            request_format = "multipart"
        response: Response = request_method(
            path,
            data=request_payload,
            format=request_format,
            **headers,
        )
        return response

    @contextmanager
    def _rolled_back(self) -> Generator[None]:
        with assume_test_silo_mode(SiloMode.MONOLITH):
            savepoints = {
                database: transaction.savepoint(using=database) for database in settings.DATABASES
            }
        try:
            yield
        finally:
            with assume_test_silo_mode(SiloMode.MONOLITH):
                for database, savepoint in reversed(savepoints.items()):
                    # A save that raised (e.g. UserRequired) marks the test transaction
                    # broken; returning to the pre-request savepoint recovers it.
                    transaction.set_rollback(False, using=database)
                    transaction.savepoint_rollback(savepoint, using=database)
            # Model/option cache writes are not transactional. Remove cached
            # deletions/updates so the next request observes the restored DB.
            cache.clear()

    def _rolled_back_mutation_request(
        self,
        endpoint: PublicMutationEndpoint,
        path: str,
        payload: dict[str, Any],
        authentication: MatrixAuthentication,
        *,
        agent_bearer: str | None = None,
        user_token_scopes: frozenset[str] | None = None,
    ) -> Response:
        with self._rolled_back():
            return self._mutation_request(
                endpoint,
                path,
                payload,
                authentication,
                agent_bearer=agent_bearer,
                user_token_scopes=user_token_scopes,
            )

    def _assert_matrix_row(
        self,
        endpoint: PublicGetEndpoint | PublicMutationEndpoint,
        authentications: tuple[MatrixAuthentication, ...],
        assert_cell: Callable[[MatrixAuthentication], None],
    ) -> None:
        """Check each credential against one fixture, as if each ran in a fresh test.

        The organization and endpoint resources cost far more to build than the requests
        do, so cells share them and roll back everything a cell writes.
        """
        # Resources are memoized on first use. Build them before the first savepoint so
        # one cell's rollback cannot delete a resource the next cell reads from the memo.
        self._path(endpoint)
        if isinstance(endpoint, PublicMutationEndpoint):
            self._mutation_payload(endpoint)
        cookies = deepcopy(self.client.cookies)
        for authentication in authentications:
            self.client.cookies = deepcopy(cookies)
            with self.subTest(authentication=authentication.value), self._rolled_back():
                assert_cell(authentication)

    def _assert_public_get_authentication(
        self,
        endpoint: PublicGetEndpoint,
        authentication: MatrixAuthentication,
        *,
        require_actionable_scope_denial: bool = False,
    ) -> None:
        path = self._path(endpoint)
        # Control-silo endpoints must execute in their declared silo, but minting is a
        # cell operation. Mint before changing silo so this tests endpoint behavior rather
        # than the test router trying (and failing) to proxy token creation to a cell.
        agent_bearer = None
        agent_scopes = None
        if authentication in {
            MatrixAuthentication.AGENT_TOKEN,
            MatrixAuthentication.SCOPED_DOWN_AGENT_TOKEN,
        }:
            requested_scopes: frozenset[str] | None = (
                frozenset()
                if authentication is MatrixAuthentication.SCOPED_DOWN_AGENT_TOKEN
                else None
            )
            with self.feature(FLAG):
                agent_bearer = self._mint_agent_token(requested_scopes=requested_scopes)
            agent_scopes = frozenset(agent_token.decode_agent_token(agent_bearer)["scopes"])
        if authentication in SERVICE_ACCOUNT_AUTHENTICATIONS:
            self._create_matrix_service_account()
        if endpoint.endpoint_name == "SeerModelsEndpoint":
            cache.set(SEER_MODELS_CACHE_KEY, {"models": ["matrix-model"]})
            self.addCleanup(cache.delete, SEER_MODELS_CACHE_KEY)
        if endpoint.endpoint_name == "GroupAutofixEndpoint":
            self.org.update_option("sentry:gen_ai_consent_v2024_11_14", True)

        silo_scope = (
            assume_test_silo_mode(endpoint.silo_mode)
            if endpoint.silo_mode is not None
            else nullcontext()
        )
        if endpoint.endpoint_name == "GroupAutofixEndpoint":
            downstream_scope: Any = patch(
                "sentry.seer.endpoints.group_ai_autofix.get_autofix_agent_state",
                return_value=None,
            )
        elif endpoint.endpoint_name == "SentryAppInstallationExternalRequestsEndpoint":
            downstream_scope = patch(
                "sentry.sentry_apps.external_requests.select_requester.SelectRequester.run",
                return_value={"choices": [["1", "Matrix issue"]]},
            )
        elif endpoint.endpoint_name == "OrganizationTraceItemAttributesEndpoint":
            downstream_scope = patch(
                "sentry.api.endpoints.organization_trace_item_attributes."
                "OrganizationTraceItemAttributesEndpoint.query_trace_attributes",
                return_value=([], None),
            )
        elif endpoint.endpoint_name == "OrganizationTraceItemStatsEndpoint":
            downstream_scope = patch(
                "sentry.api.endpoints.organization_trace_item_stats.Spans.run_table_query",
                return_value={"data": []},
            )
        elif endpoint.endpoint_name == "OrganizationIntegrationChannelValidateEndpoint":
            downstream_scope = patch(
                "sentry.integrations.api.endpoints.organization_integration_channel_validate.get_channel_id",
                return_value=SimpleNamespace(channel_id="C123"),
            )
        elif endpoint.endpoint_name in {
            "OrganizationProfilingChunksEndpoint",
            "OrganizationProfilingFlamegraphEndpoint",
        }:
            downstream_scope = patch(
                "sentry.api.endpoints.organization_profiling_profiles.proxy_profiling_service",
                return_value=HttpResponse(status=200),
            )
        elif endpoint.endpoint_name == "ProjectProfilingProfileEndpoint":
            downstream_scope = patch(
                "sentry.api.endpoints.project_profiling_profile.get_from_profiling_service",
                return_value=SimpleNamespace(
                    status=200,
                    data=b'{"metadata":{"version":""}}',
                    headers={},
                ),
            )
        else:
            downstream_scope = nullcontext()
        with silo_scope, downstream_scope, self.feature(self._feature_flags(endpoint)):
            baseline = self.client.get(path)
            authorization_oracle = baseline
            if authentication in {
                MatrixAuthentication.AGENT_TOKEN,
                MatrixAuthentication.SCOPED_DOWN_AGENT_TOKEN,
            }:
                assert agent_scopes is not None
                authorization_oracle = self._request(
                    path,
                    MatrixAuthentication.USER_TOKEN,
                    user_token_scopes=agent_scopes,
                )
            elif authentication in SERVICE_ACCOUNT_AUTHENTICATIONS:
                authorization_oracle = self._request(
                    path,
                    MatrixAuthentication.USER_TOKEN,
                    user_token_scopes=SERVICE_ACCOUNT_SCOPES,
                )
            response = (
                baseline
                if authentication is MatrixAuthentication.SESSION
                else self._request(path, authentication, agent_bearer=agent_bearer)
            )

        # File downloads stream their body. Read it so the file is closed. The assertions
        # below only compare the content of error responses, which don't stream.
        closed: set[int] = set()
        for streamed in (baseline, authorization_oracle, response):
            if id(streamed) not in closed and is_streaming_response(streamed):
                close_streaming_response(streamed)
                closed.add(id(streamed))

        assert baseline.status_code < 500, baseline.content
        expected_baseline_status = OUTER_BOUNDARY_GET_STATUSES.get(endpoint.endpoint_name, 200)
        assert baseline.status_code == expected_baseline_status, baseline.content
        if (
            endpoint.endpoint_name in SERVICE_ACCOUNT_SELF_ENDPOINT_NAMES
            and authentication in SERVICE_ACCOUNT_AUTHENTICATIONS
        ):
            assert response.status_code == 200, (endpoint.path_template, response.content)
            assert response.data["kind"] == "service_account"
            return
        if (
            endpoint.endpoint_name in USER_GLOBAL_ENDPOINT_NAMES
            and authentication in NON_PERSON_AUTHENTICATIONS
        ) or (
            endpoint.endpoint_name in SESSION_OR_OAUTH_APP_ONLY_ENDPOINTS
            and authentication not in TOKENLESS_AUTHENTICATIONS
        ):
            assert response.status_code in {401, 403}, (
                endpoint.path_template,
                authentication,
                response.content,
            )
            return
        if authentication in SERVICE_ACCOUNT_AUTHENTICATIONS:
            self._assert_service_account_outcome(
                endpoint, authentication, authorization_oracle, response
            )
            return

        # Successful representations can legitimately differ by credential (for
        # example, an ``access`` field must reflect narrower token scopes), and
        # time-series values can advance between requests. Endpoint-specific tests own
        # payload semantics; this matrix owns authentication and permission outcomes.
        responses_match = response.status_code == authorization_oracle.status_code and (
            authorization_oracle.status_code < 400
            or response.content == authorization_oracle.content
        )
        if require_actionable_scope_denial and authentication in {
            MatrixAuthentication.AGENT_TOKEN,
            MatrixAuthentication.SCOPED_DOWN_AGENT_TOKEN,
        }:
            assert agent_scopes is not None
            if not endpoint.allowed_scopes.intersection(agent_scopes):
                assert response.status_code == 403, response.content
                assert response.get("WWW-Authenticate", "").startswith(
                    'Bearer error="insufficient_scope", scope="'
                ), response.items()
        assert responses_match, (
            endpoint.path_template,
            authentication,
            authorization_oracle.content,
            response.content,
        )

    def _downstream_scope(self, endpoint: PublicMutationEndpoint) -> Any:
        """Stub services outside Sentry that a mutation would otherwise call."""
        if endpoint.endpoint_name == "GroupAutofixEndpoint":
            downstream_scope = ExitStack()
            downstream_scope.enter_context(
                patch(
                    "sentry.seer.endpoints.group_ai_autofix.trigger_autofix_agent",
                    return_value=SimpleNamespace(seer_run_state_id=1, uuid=uuid4()),
                )
            )
            downstream_scope.enter_context(
                patch(
                    "sentry.seer.endpoints.group_ai_autofix.is_single_run_record",
                    return_value=False,
                )
            )
            # Kickoffs are gated on Seer setup (SCM integration + linked repos)
            # mirroring the frontend; that gate is owned by test_group_ai_autofix,
            # so assume a configured project and keep this matrix about auth.
            downstream_scope.enter_context(
                patch(
                    "sentry.seer.endpoints.group_ai_autofix.has_supported_scm_integration",
                    return_value=True,
                )
            )
            downstream_scope.enter_context(
                patch(
                    "sentry.seer.endpoints.group_ai_autofix.has_project_connected_repos",
                    return_value=True,
                )
            )
            return downstream_scope
        if endpoint.endpoint_name == "SentryAppInstallationExternalIssueActionsEndpoint":
            return patch(
                "sentry.sentry_apps.external_requests.issue_link_requester.IssueLinkRequester.run",
                return_value={
                    "project": "Matrix",
                    "identifier": "1",
                    "webUrl": "https://example.com/issues/1",
                },
            )
        if endpoint.endpoint_name == "OrganizationTraceItemAttributeContextEndpoint":
            return patch(
                "sentry.api.endpoints.organization_trace_item_attribute_context."
                "attribute_exists_in_storage",
                return_value=True,
            )
        return nullcontext()

    def _assert_public_mutation_authentication(
        self,
        endpoint: PublicMutationEndpoint,
        authentication: MatrixAuthentication,
    ) -> None:
        path = self._path(endpoint)
        payload = self._mutation_payload(endpoint)

        agent_bearer = None
        agent_scopes = None
        if authentication in {
            MatrixAuthentication.AGENT_TOKEN,
            MatrixAuthentication.SCOPED_DOWN_AGENT_TOKEN,
            MatrixAuthentication.APPROVED_AGENT_TOKEN,
        }:
            approved_scopes: frozenset[str] = frozenset()
            requested_scopes: frozenset[str] | None = None
            if authentication is MatrixAuthentication.APPROVED_AGENT_TOKEN:
                approved_scopes = frozenset(
                    endpoint.allowed_scopes
                    - agent_token.readonly_scopes()
                    - settings.SENTRY_TOKEN_ONLY_SCOPES
                    # Roles only grant these once their rollout flag is on, so an owner
                    # cannot approve them yet.
                    - settings.GRANULAR_SCOPES
                )
                assert approved_scopes, endpoint
            elif authentication is MatrixAuthentication.SCOPED_DOWN_AGENT_TOKEN:
                requested_scopes = frozenset()
            with self.feature(FLAG):
                agent_bearer = self._mint_agent_token(
                    approved_scopes=approved_scopes,
                    requested_scopes=requested_scopes,
                )
            agent_scopes = frozenset(agent_token.decode_agent_token(agent_bearer)["scopes"])
        if authentication in SERVICE_ACCOUNT_AUTHENTICATIONS:
            self._create_matrix_service_account()

        silo_scope = (
            assume_test_silo_mode(endpoint.silo_mode)
            if endpoint.silo_mode is not None
            else nullcontext()
        )
        with (
            silo_scope,
            self._downstream_scope(endpoint),
            self.feature(self._feature_flags(endpoint)),
        ):
            # The session control proves the fixture can execute the operation. Roll it
            # back before replaying the same mutation with each matrix credential.
            baseline = self._rolled_back_mutation_request(
                endpoint,
                path,
                payload,
                MatrixAuthentication.SESSION,
            )

            authorization_oracle = baseline
            if authentication in {
                MatrixAuthentication.AGENT_TOKEN,
                MatrixAuthentication.SCOPED_DOWN_AGENT_TOKEN,
                MatrixAuthentication.APPROVED_AGENT_TOKEN,
            }:
                assert agent_scopes is not None
                authorization_oracle = self._rolled_back_mutation_request(
                    endpoint,
                    path,
                    payload,
                    MatrixAuthentication.USER_TOKEN,
                    user_token_scopes=agent_scopes,
                )
            elif authentication in SERVICE_ACCOUNT_AUTHENTICATIONS:
                authorization_oracle = self._rolled_back_mutation_request(
                    endpoint,
                    path,
                    payload,
                    MatrixAuthentication.USER_TOKEN,
                    user_token_scopes=SERVICE_ACCOUNT_SCOPES,
                )

            response = (
                baseline
                if authentication is MatrixAuthentication.SESSION
                else self._rolled_back_mutation_request(
                    endpoint,
                    path,
                    payload,
                    authentication,
                    agent_bearer=agent_bearer,
                )
            )

        assert baseline.status_code < 500, baseline.content
        outer_status = OUTER_BOUNDARY_MUTATION_STATUSES.get(
            (endpoint.endpoint_name, endpoint.method)
        )
        if outer_status is None:
            assert baseline.status_code < 400, (
                endpoint.endpoint_name,
                endpoint.method,
                baseline.content,
            )
        else:
            assert baseline.status_code == outer_status, baseline.content
        if (
            endpoint.endpoint_name in SESSION_OR_OAUTH_APP_ONLY_ENDPOINTS
            and authentication not in TOKENLESS_AUTHENTICATIONS
        ):
            assert response.status_code in {401, 403}, (
                endpoint.path_template,
                endpoint.method,
                authentication,
                response.content,
            )
            return
        if authentication in SERVICE_ACCOUNT_AUTHENTICATIONS:
            self._assert_service_account_outcome(
                endpoint, authentication, authorization_oracle, response
            )
            return

        if (
            authentication is MatrixAuthentication.APPROVED_AGENT_TOKEN
            and (endpoint.endpoint_name, endpoint.method) in AGENT_SUDO_BOUNDARY_MUTATIONS
        ):
            assert authorization_oracle.status_code < 400, authorization_oracle.content
            assert response.status_code == 401, response.content
            assert response.data["detail"]["code"] == "sudo-required"
            return

        responses_match = response.status_code == authorization_oracle.status_code and (
            authorization_oracle.status_code < 400
            or response.content == authorization_oracle.content
        )
        if authentication in {
            MatrixAuthentication.AGENT_TOKEN,
            MatrixAuthentication.SCOPED_DOWN_AGENT_TOKEN,
        }:
            assert agent_scopes is not None
            if not endpoint.allowed_scopes.intersection(agent_scopes):
                correctly_denied = response.status_code == 403 and response.get(
                    "WWW-Authenticate", ""
                ).startswith('Bearer error="insufficient_scope"')
                assert correctly_denied, response.content

        assert responses_match, (
            endpoint.path_template,
            endpoint.method,
            authentication,
            authorization_oracle.content,
            response.content,
        )

    @staticmethod
    def _table_rows(database: str, table: str) -> set[tuple[Any, ...]]:
        columns = "id, category" if table in _OUTBOX_TABLES else "id"
        with connections[database].cursor() as cursor:
            cursor.execute(f'SELECT {columns} FROM "{table}"')
            return set(cursor.fetchall())

    def _assert_idempotent_replay(self, endpoint: PublicMutationEndpoint) -> None:
        """Resend a write declared in `idempotent_methods` and check it changes nothing.

        The declaration stays the source of truth: this only exercises one payload.
        """
        path = self._path(endpoint)
        payload = self._mutation_payload(endpoint)
        silo_scope = (
            assume_test_silo_mode(endpoint.silo_mode)
            if endpoint.silo_mode is not None
            else nullcontext()
        )
        with (
            silo_scope,
            self._downstream_scope(endpoint),
            self.feature(self._feature_flags(endpoint)),
        ):
            first = self._mutation_request(endpoint, path, payload, MatrixAuthentication.SESSION)
            assert first.status_code < 400, (endpoint.endpoint_name, endpoint.method, first.content)

            emails_sent = len(mail.outbox)
            with assume_test_silo_mode(SiloMode.MONOLITH):
                savepoints = {
                    database: transaction.savepoint(using=database)
                    for database in settings.DATABASES
                }
            with ExitStack() as stack:
                captured = {
                    database: stack.enter_context(CaptureQueriesContext(connections[database]))
                    for database in settings.DATABASES
                }
                burst = stack.enter_context(BurstTaskRunner())
                # Exits first, so callbacks run while queries and tasks are still captured.
                for database in settings.DATABASES:
                    stack.enter_context(self.captureOnCommitCallbacks(using=database, execute=True))
                replay = self._mutation_request(
                    endpoint, path, payload, MatrixAuthentication.SESSION
                )

            # An INSERT can fail and be swallowed, as get_or_create does. Compare rows
            # with and without the replay to keep only inserts that persisted.
            tables = {
                (database, match.group(1))
                for database, context in captured.items()
                for query in context.captured_queries
                if (match := _INSERT_TABLE.match(query["sql"]))
            }
            with assume_test_silo_mode(SiloMode.MONOLITH):
                with_replay = {key: self._table_rows(*key) for key in tables}
                for database, savepoint in reversed(savepoints.items()):
                    transaction.savepoint_rollback(savepoint, using=database)
                new_rows = {key: rows - self._table_rows(*key) for key, rows in with_replay.items()}

        assert replay.status_code < 400, (endpoint.endpoint_name, endpoint.method, replay.content)
        inserted = sorted(
            table for (_db, table), rows in new_rows.items() if rows and table not in _OUTBOX_TABLES
        )
        assert not inserted, (endpoint.endpoint_name, endpoint.method, "inserted rows", inserted)
        outbox_events = sorted(
            {
                OutboxCategory(category).name
                for (_db, table), rows in new_rows.items()
                if table in _OUTBOX_TABLES
                for _id, category in rows
                if category not in REPLAY_SAFE_OUTBOX_CATEGORIES
            }
        )
        assert not outbox_events, (endpoint.endpoint_name, endpoint.method, "outbox", outbox_events)
        queued = sorted(
            task.name
            for task, _args, _kwargs in burst.queue
            if task.name not in REPLAY_CONVERGING_TASKS
        )
        assert not queued, (endpoint.endpoint_name, endpoint.method, "queued tasks", queued)
        assert len(mail.outbox) == emails_sent, (endpoint.endpoint_name, endpoint.method)


def _mark_service_account_gap[F: Callable[..., None]](test: F, test_id: str) -> F:
    gap = SERVICE_ACCOUNT_KNOWN_GAPS.get(test_id)
    if gap is None:
        return test
    return pytest.mark.xfail(strict=True, reason=gap.value)(test)


def _install_matrix_row_tests[E: (PublicGetEndpoint, PublicMutationEndpoint)](
    prefix: str,
    endpoints: Sequence[E],
    authentications: tuple[MatrixAuthentication, ...],
    assert_cell: Callable[[AgentTokenPublicGetMatrixTest, E, MatrixAuthentication], None],
) -> None:
    """Generate real unittest methods because pytest cannot parametrize APITestCase.

    Each endpoint gets one method that checks every credential as a subtest. A known
    service-account gap gets a strict-xfail method per service-account credential so
    fixing it on either path still fails.
    """
    # The service-account cells enable a feature for the rest of their test, so they run last.
    assert (
        authentications[-len(SERVICE_ACCOUNT_AUTHENTICATIONS) :] == SERVICE_ACCOUNT_AUTHENTICATIONS
    )

    def install(name: str, test: Callable[[AgentTokenPublicGetMatrixTest], None]) -> None:
        test.__name__ = name
        setattr(AgentTokenPublicGetMatrixTest, name, test)

    def row_test(
        endpoint: E, row_authentications: tuple[MatrixAuthentication, ...]
    ) -> Callable[[AgentTokenPublicGetMatrixTest], None]:
        def test_matrix_row(self: AgentTokenPublicGetMatrixTest) -> None:
            self._assert_matrix_row(
                endpoint,
                row_authentications,
                lambda authentication: assert_cell(self, endpoint, authentication),
            )

        return test_matrix_row

    def gap_test(
        endpoint: E, authentication: MatrixAuthentication
    ) -> Callable[[AgentTokenPublicGetMatrixTest], None]:
        def test_gap_cell(self: AgentTokenPublicGetMatrixTest) -> None:
            assert_cell(self, endpoint, authentication)

        return _mark_service_account_gap(test_gap_cell, endpoint.test_id)

    for index, endpoint in enumerate(endpoints):
        name = f"{prefix}_{index:03d}_{endpoint.test_id}"
        if endpoint.test_id in SERVICE_ACCOUNT_KNOWN_GAPS:
            install(
                name,
                row_test(endpoint, authentications[: -len(SERVICE_ACCOUNT_AUTHENTICATIONS)]),
            )
            for authentication in SERVICE_ACCOUNT_AUTHENTICATIONS:
                install(f"{name}_{authentication.value}", gap_test(endpoint, authentication))
        else:
            install(name, row_test(endpoint, authentications))


_install_matrix_row_tests(
    "test_public_get",
    PUBLIC_GET_ENDPOINTS,
    PUBLIC_GET_AUTHENTICATIONS,
    lambda self, endpoint, authentication: self._assert_public_get_authentication(
        endpoint, authentication
    ),
)
_install_matrix_row_tests(
    "test_public_mutation",
    PUBLIC_MUTATION_ENDPOINTS,
    PUBLIC_MUTATION_AUTHENTICATIONS,
    lambda self, endpoint, authentication: self._assert_public_mutation_authentication(
        endpoint, authentication
    ),
)
_install_matrix_row_tests(
    "test_private_helper_get",
    PRIVATE_HELPER_GET_ENDPOINTS,
    PUBLIC_GET_AUTHENTICATIONS,
    lambda self, endpoint, authentication: self._assert_public_get_authentication(
        endpoint, authentication, require_actionable_scope_denial=True
    ),
)


def _install_idempotent_replay_tests() -> None:
    """One test per write an endpoint declares in `idempotent_methods`."""
    # Issue routes reach the same view and method under two paths.
    endpoints = {
        endpoint.test_id: endpoint for endpoint in PUBLIC_MUTATION_ENDPOINTS if endpoint.idempotent
    }
    for test_id, endpoint in endpoints.items():

        def test_replay(
            self: AgentTokenPublicGetMatrixTest,
            endpoint: PublicMutationEndpoint = endpoint,
        ) -> None:
            self._assert_idempotent_replay(endpoint)

        test_replay.__name__ = f"test_idempotent_replay_{test_id}"
        setattr(AgentTokenPublicGetMatrixTest, test_replay.__name__, test_replay)


_install_idempotent_replay_tests()


def _install_disallowed_agent_token_boundary_matrix_tests() -> None:
    for authentication in (
        MatrixAuthentication.AGENT_TOKEN,
        MatrixAuthentication.SCOPED_DOWN_AGENT_TOKEN,
        MatrixAuthentication.APPROVED_AGENT_TOKEN,
    ):

        def test_matrix_cell(
            self: OrganizationAgentTokenTest,
            authentication: MatrixAuthentication = authentication,
        ) -> None:
            self._assert_agent_token_cannot_use_user_account_or_relocation_workflows(authentication)

        test_matrix_cell.__name__ = f"test_disallowed_agent_token_workflows_{authentication.value}"
        test_matrix_cell = pytest.mark.seer_agent_token_matrix(test_matrix_cell)
        setattr(OrganizationAgentTokenTest, test_matrix_cell.__name__, test_matrix_cell)


_install_disallowed_agent_token_boundary_matrix_tests()


def _install_user_global_boundary_matrix_tests() -> None:
    for index, endpoint in enumerate(USER_GLOBAL_GET_ENDPOINTS):

        def test_matrix_cell(
            self: OrganizationAgentTokenTest,
            endpoint: PublicGetEndpoint = endpoint,
        ) -> None:
            self._assert_user_global_get_denied(endpoint)

        test_matrix_cell.__name__ = (
            f"test_user_global_get_{index:03d}_{endpoint.test_id}_agent_token"
        )
        test_matrix_cell = pytest.mark.seer_agent_token_matrix(test_matrix_cell)
        setattr(OrganizationAgentTokenTest, test_matrix_cell.__name__, test_matrix_cell)


_install_user_global_boundary_matrix_tests()


def _install_service_account_user_global_matrix_tests() -> None:
    for index, endpoint in enumerate(USER_GLOBAL_GET_ENDPOINTS):
        for authentication in SERVICE_ACCOUNT_AUTHENTICATIONS:

            def test_matrix_cell(
                self: AgentTokenPublicGetMatrixTest,
                endpoint: PublicGetEndpoint = endpoint,
                authentication: MatrixAuthentication = authentication,
            ) -> None:
                self._assert_service_account_user_global_get(endpoint, authentication)

            test_matrix_cell.__name__ = (
                f"test_user_global_get_{index:03d}_{endpoint.test_id}_{authentication.value}"
            )
            setattr(AgentTokenPublicGetMatrixTest, test_matrix_cell.__name__, test_matrix_cell)


_install_service_account_user_global_matrix_tests()
