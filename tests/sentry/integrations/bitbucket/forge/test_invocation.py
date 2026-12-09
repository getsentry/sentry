from __future__ import annotations

import pytest
from django.test import RequestFactory

from sentry.integrations.atlassian_forge.invocation_token import (
    ForgeInvocation,
    ForgeRequestError,
)
from sentry.integrations.bitbucket.forge.invocation import (
    authenticate_bitbucket_forge_request,
    braced_uuid,
    installation_workspace_uuid,
    is_bitbucket_api_base_url,
)
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.options import override_options
from sentry.utils import jwt

BITBUCKET_APP = "ari:cloud:ecosystem::app/bitbucket"
JIRA_APP = "ari:cloud:ecosystem::app/jira"


class AuthenticateBitbucketForgeRequestTest(TestCase):
    @override_options(
        {"bitbucket.forge.app-ids": [BITBUCKET_APP], "jira.forge.app-ids": [JIRA_APP]}
    )
    def test_rejects_tokens_for_apps_other_than_bitbucket(self) -> None:
        # Rejected on its audience, before any signing key is fetched.
        token = jwt.encode({"aud": JIRA_APP}, "unused", headers={"kid": "key"})
        request = RequestFactory().post("/", headers={"Authorization": f"Bearer {token}"})

        with pytest.raises(ForgeRequestError) as excinfo:
            authenticate_bitbucket_forge_request(request, module_key="repository-push")
        assert excinfo.value.status == 401


def test_braced_uuid() -> None:
    uuid = "11111111-2222-3333-4444-555555555555"
    assert braced_uuid(uuid) == f"{{{uuid}}}"
    assert braced_uuid(f"{{{uuid}}}") == f"{{{uuid}}}"
    assert braced_uuid("not-a-uuid") is None
    assert braced_uuid(None) is None


WORKSPACE_UUID = "{b7ea02c9-0871-4858-a2a6-a190d7de977c}"
OTHER_WORKSPACE_UUID = "{11111111-2222-3333-4444-555555555555}"


def _invocation(workspace_id: str | None = None) -> ForgeInvocation:
    return ForgeInvocation(
        app_id=BITBUCKET_APP,
        installation_id="ari:cloud:ecosystem::installation/test",
        api_base_url="https://api.bitbucket.org",
        cloud_id=None,
        environment_type="DEVELOPMENT",
        module_key="installation",
        principal=None,
        workspace_id=workspace_id,
    )


def test_installation_workspace_uuid() -> None:
    ari = f"ari:cloud:bitbucket::workspace/{WORKSPACE_UUID.strip('{}')}"
    other_ari = f"ari:cloud:bitbucket::workspace/{OTHER_WORKSPACE_UUID.strip('{}')}"
    # The signed context, then the lifecycle event's context ARI.
    assert installation_workspace_uuid(_invocation(WORKSPACE_UUID), {}) == WORKSPACE_UUID
    assert installation_workspace_uuid(_invocation(), {"context": ari}) == WORKSPACE_UUID
    assert (
        installation_workspace_uuid(_invocation(WORKSPACE_UUID), {"context": ari}) == WORKSPACE_UUID
    )
    # A body that disagrees with the signed context.
    assert installation_workspace_uuid(_invocation(WORKSPACE_UUID), {"context": other_ari}) is None
    assert installation_workspace_uuid(_invocation(), {}) is None
    assert (
        installation_workspace_uuid(_invocation(), {"context": "ari:cloud:jira::site/abc"}) is None
    )


def test_is_bitbucket_api_base_url() -> None:
    assert is_bitbucket_api_base_url("https://api.bitbucket.org")
    assert is_bitbucket_api_base_url("https://api.atlassian.com/ex/bitbucket/abc-123")
    assert not is_bitbucket_api_base_url("https://api.atlassian.com/ex/bitbucket/")
    assert not is_bitbucket_api_base_url("https://api.atlassian.com/ex/bitbucket/a/b")
    assert not is_bitbucket_api_base_url("https://api.atlassian.com/ex/jira/abc-123")
    assert not is_bitbucket_api_base_url("https://api.bitbucket.org.attacker.example.com")
