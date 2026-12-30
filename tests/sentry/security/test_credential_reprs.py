"""
Logs, tracebacks and Sentry events write the `repr()` of the objects they hold, so an object that
holds a credential has to leave it out of its own.
"""

import pytest

from sentry.api.invite_helper import InviteDetails
from sentry.auth.services.auth.model import RpcAuthIdentity, RpcAuthProvider
from sentry.backup.services.import_export.model import RpcExportOk, RpcPrimaryKeyMap
from sentry.conduit.auth import ConduitCredentials
from sentry.hybridcloud.models.apikeyreplica import ApiKeyReplica
from sentry.hybridcloud.models.apitokenreplica import ApiTokenReplica
from sentry.integrations.claude_code.integration import ClaudeCodeIntegrationMetadata
from sentry.integrations.cursor.integration import CursorIntegrationMetadata
from sentry.integrations.cursor.models import CursorAgentLaunchRequestWebhook
from sentry.integrations.services.github_copilot_identity.model import RpcGitHubCopilotIdentity
from sentry.models.apikey import ApiKey
from sentry.models.apitoken import ApiToken
from sentry.models.options.option import ControlOption, Option
from sentry.models.options.organization_option import OrganizationOption
from sentry.models.options.project_option import ProjectOption
from sentry.organizations.services.organization.model import RpcOrganizationMember
from sentry.sentry_apps.models.sentry_app_installation import SentryAppInstallation
from sentry.sentry_apps.token_exchange.grant_exchanger import GrantExchanger
from sentry.sentry_apps.token_exchange.refresher import Refresher
from sentry.users.models.lostpasswordhash import LostPasswordHash
from sentry.users.models.user import User
from sentry.users.models.user_merge_verification_code import UserMergeVerificationCode
from sentry.users.models.user_option import UserOption
from sentry.users.services.user_option.model import RpcUserOption

SECRET = "the-secret"


@pytest.mark.parametrize(
    "holder",
    [
        ApiKey(key=SECRET),
        ApiKeyReplica(key=SECRET),
        ApiToken(token=SECRET, refresh_token=SECRET),
        ApiTokenReplica(token=SECRET),
        ControlOption(key="option", value=SECRET),
        LostPasswordHash(hash=SECRET),
        Option(key="option", value=SECRET),
        OrganizationOption(key="option", value=SECRET),
        ProjectOption(key="option", value=SECRET),
        UserMergeVerificationCode(token=SECRET),
        UserOption(key="option", value=SECRET),
        RpcAuthIdentity(data={"access_token": SECRET}),
        RpcAuthProvider(config={"client_secret": SECRET}),
        RpcExportOk(mapped_pks=RpcPrimaryKeyMap(), json_data=SECRET),
        RpcGitHubCopilotIdentity(id=1, user_id=1, github_id="1", data={"access_token": SECRET}),
        RpcOrganizationMember(token=SECRET, legacy_token=SECRET, invitation_link=SECRET),
        RpcUserOption(key="option", value=SECRET),
        ClaudeCodeIntegrationMetadata(api_key=SECRET),
        ConduitCredentials(token=SECRET, channel_id="1", url="https://example.com"),
        CursorAgentLaunchRequestWebhook(url="https://example.com", secret=SECRET),
        CursorIntegrationMetadata(api_key=SECRET, webhook_secret=SECRET),
        GrantExchanger(install=SentryAppInstallation(), code=SECRET, client_id="1", user=User()),
        InviteDetails(invite_token=SECRET, invite_member_id=1, invite_organization_id=1),
        Refresher(
            install=SentryAppInstallation(), refresh_token=SECRET, client_id="1", user=User()
        ),
    ],
    ids=lambda holder: type(holder).__name__,
)
def test_repr_leaves_out_the_credential(holder: object) -> None:
    assert SECRET not in repr(holder)
