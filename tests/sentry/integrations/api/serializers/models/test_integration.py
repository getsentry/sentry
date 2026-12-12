from unittest import mock
from unittest.mock import patch

from sentry.api.serializers import serialize
from sentry.integrations.api.serializers.models import integration as integration_serializer
from sentry.integrations.utils.github_permission_tiers import PR_ITERATION_TIER, TIERS
from sentry.integrations.utils.github_permissions import GITHUB_APP_LATEST_PERMISSIONS
from sentry.shared_integrations.exceptions import ApiError
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.options import override_options
from sentry.testutils.silo import control_silo_test

FRESH_REFRESH_AT = "2026-08-01T00:00:00"
STALE_REFRESH_AT = "2026-07-01T00:00:00"


@control_silo_test
class IntegrationSerializerTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.user = self.create_user()
        self.organization = self.create_organization(owner=self.user)

    def test_other_provider_has_null_out_of_date(self) -> None:
        integration = self.create_provider_integration(
            provider="opsgenie",
            external_id="opsgenie:1",
            name="Team A",
            metadata={"permissions": {"contents": "read"}},
        )

        result = serialize(integration, self.user)

        assert result["outOfDate"] is None

    @mock.patch.dict(GITHUB_APP_LATEST_PERMISSIONS, {"contents": "write"}, clear=True)
    def test_github_out_of_date_when_missing_permissions(self) -> None:
        integration = self.create_provider_integration(
            provider="github",
            external_id="1",
            name="octocat",
            metadata={
                "permissions": {"contents": "read"},
                "last_refresh_at": FRESH_REFRESH_AT,
            },
        )

        result = serialize(integration, self.user)

        assert result["outOfDate"] is True

    @mock.patch.dict(GITHUB_APP_LATEST_PERMISSIONS, {"contents": "write"}, clear=True)
    def test_github_not_out_of_date_when_permissions_satisfied(self) -> None:
        integration = self.create_provider_integration(
            provider="github",
            external_id="2",
            name="octocat",
            metadata={
                "permissions": {"contents": "write"},
                "last_refresh_at": FRESH_REFRESH_AT,
            },
        )

        result = serialize(integration, self.user)

        assert result["outOfDate"] is False

    @mock.patch.dict(GITHUB_APP_LATEST_PERMISSIONS, {"contents": "write"}, clear=True)
    def test_github_warns_when_out_of_date_is_a_guess(self) -> None:
        """A snapshot from before the app changed still shows the banner.

        It was read against the old required set, so it may be naming a
        permission this install was never asked for. The warning is how we find
        out how often that happens before changing what users see.
        """
        integration = self.create_provider_integration(
            provider="github",
            external_id="6",
            name="octocat",
            metadata={
                "permissions": {"contents": "read"},
                "last_refresh_at": STALE_REFRESH_AT,
            },
        )

        with mock.patch.object(integration_serializer.logger, "warning") as mock_warning:
            result = serialize(integration, self.user)

        assert result["outOfDate"] is True
        assert mock_warning.call_args.args[0] == "github_permissions.stale_snapshot"

    @mock.patch.dict(GITHUB_APP_LATEST_PERMISSIONS, {"contents": "write"}, clear=True)
    def test_github_warns_without_a_refresh_timestamp(self) -> None:
        integration = self.create_provider_integration(
            provider="github",
            external_id="7",
            name="octocat",
            metadata={"permissions": {"contents": "read"}},
        )

        with mock.patch.object(integration_serializer.logger, "warning") as mock_warning:
            result = serialize(integration, self.user)

        assert result["outOfDate"] is True
        assert mock_warning.call_args.args[0] == "github_permissions.stale_snapshot"

    @mock.patch.dict(GITHUB_APP_LATEST_PERMISSIONS, {"contents": "write"}, clear=True)
    def test_github_does_not_warn_when_a_stale_snapshot_looks_complete(self) -> None:
        """Nothing to guess about: we are not telling the user anything."""
        integration = self.create_provider_integration(
            provider="github",
            external_id="8",
            name="octocat",
            metadata={
                "permissions": {"contents": "write"},
                "last_refresh_at": STALE_REFRESH_AT,
            },
        )

        with mock.patch.object(integration_serializer.logger, "warning") as mock_warning:
            result = serialize(integration, self.user)

        assert result["outOfDate"] is False
        assert not mock_warning.called

    def test_github_missing_features_lists_tiers_oldest_first(self) -> None:
        # only the PR iteration tier is missing.
        integration = self.create_provider_integration(
            provider="github",
            external_id="3",
            name="octocat",
            metadata={
                "permissions": {
                    "administration": "read",
                    "issues": "write",
                    "metadata": "read",
                    "repository_hooks": "write",
                    "pull_requests": "write",
                    "checks": "write",
                    "statuses": "write",
                    "contents": "write",
                }
            },
        )

        result = serialize(integration, self.user)

        assert result["outOfDate"] is True
        assert result["missingFeatures"] == [
            {
                "key": PR_ITERATION_TIER.key,
                "description": PR_ITERATION_TIER.description,
            }
        ]

    def test_github_missing_features_lists_every_tier_when_permissions_are_null(self) -> None:
        integration = self.create_provider_integration(
            provider="github",
            external_id="4",
            name="octocat",
            metadata={"permissions": None},
        )

        result = serialize(integration, self.user)

        assert result["outOfDate"] is True
        assert result["missingFeatures"] == [
            {"key": tier.key, "description": tier.description} for tier in reversed(TIERS)
        ]

    def test_github_missing_features_lists_every_tier_when_permissions_are_absent(self) -> None:
        integration = self.create_provider_integration(
            provider="github", external_id="5", name="octocat", metadata={}
        )

        result = serialize(integration, self.user)

        assert result["outOfDate"] is True
        assert result["missingFeatures"] == [
            {"key": tier.key, "description": tier.description} for tier in reversed(TIERS)
        ]

    def test_slack_missing_mentions_feature(self) -> None:
        integration = self.create_provider_integration(
            provider="slack",
            external_id="T123",
            name="Workspace",
            metadata={"scopes": ["channels:history", "chat:write"]},
        )

        result = serialize(integration, self.user)

        assert result["outOfDate"] is True
        assert result["missingFeatures"] == [
            {
                "key": "seer_mentions",
                "description": (
                    "Mention @Sentry in Slack to ask any questions and investigate issues."
                ),
            }
        ]

    def test_slack_missing_features_when_scopes_are_absent(self) -> None:
        integration = self.create_provider_integration(
            provider="slack", external_id="T123", name="Workspace", metadata={}
        )

        result = serialize(integration, self.user)

        assert result["outOfDate"] is True
        assert [feature["key"] for feature in result["missingFeatures"]] == ["seer_mentions"]

    def test_slack_missing_features_when_scopes_are_null(self) -> None:
        integration = self.create_provider_integration(
            provider="slack", external_id="T123", name="Workspace", metadata={"scopes": None}
        )

        result = serialize(integration, self.user)

        assert result["outOfDate"] is True
        assert [feature["key"] for feature in result["missingFeatures"]] == ["seer_mentions"]

    def test_slack_missing_features_when_scopes_are_empty(self) -> None:
        integration = self.create_provider_integration(
            provider="slack", external_id="T123", name="Workspace", metadata={"scopes": []}
        )

        result = serialize(integration, self.user)

        assert result["outOfDate"] is True
        assert [feature["key"] for feature in result["missingFeatures"]] == ["seer_mentions"]

    @override_options({"slack.oauth-required-scopes": ["app_mentions:read", "chat:write"]})
    def test_slack_required_scopes_satisfy_upgrade(self) -> None:
        integration = self.create_provider_integration(
            provider="slack",
            external_id="T123",
            name="Workspace",
            metadata={"scopes": ["app_mentions:read", "chat:write"]},
        )

        result = serialize(integration, self.user)

        assert result["outOfDate"] is False
        assert result["missingFeatures"] == []

    @override_options(
        {
            "slack.oauth-required-scopes": ["chat:write"],
            "slack.oauth-optional-scopes": ["channels:history", "app_mentions:read"],
        }
    )
    def test_slack_missing_optional_scopes_do_not_mark_out_of_date(self) -> None:
        integration = self.create_provider_integration(
            provider="slack",
            external_id="T123",
            name="Workspace",
            metadata={"scopes": ["chat:write"]},
        )

        result = serialize(integration, self.user)

        assert result["outOfDate"] is False
        assert result["missingFeatures"] == []

    @override_options({"slack.oauth-required-scopes": ["chat:write", "commands"]})
    def test_slack_missing_required_scope_without_a_feature(self) -> None:
        integration = self.create_provider_integration(
            provider="slack",
            external_id="T123",
            name="Workspace",
            metadata={"scopes": ["chat:write"]},
        )

        result = serialize(integration, self.user)

        assert result["outOfDate"] is True
        assert result["missingFeatures"] == []

    @override_options(
        {
            "slack.oauth-required-scopes": ["app_mentions:read"],
            "slack-staging.additional-oauth-required-scopes": ["assistant:write"],
        }
    )
    def test_slack_staging_missing_direct_messages_feature(self) -> None:
        integration = self.create_provider_integration(
            provider="slack_staging",
            external_id="T123",
            name="Workspace",
            metadata={"scopes": ["app_mentions:read"]},
        )

        result = serialize(integration, self.user)

        assert result["outOfDate"] is True
        assert result["missingFeatures"] == [
            {
                "key": "seer_direct_messages",
                "description": (
                    "Message Sentry directly in Slack to ask questions and investigate issues."
                ),
            }
        ]

    @override_options(
        {
            "slack.oauth-required-scopes": ["app_mentions:read"],
            "slack-staging.additional-oauth-required-scopes": ["assistant:write"],
        }
    )
    def test_slack_staging_scopes_do_not_affect_production(self) -> None:
        integration = self.create_provider_integration(
            provider="slack",
            external_id="T123",
            name="Workspace",
            metadata={"scopes": ["app_mentions:read"]},
        )

        result = serialize(integration, self.user)

        assert result["outOfDate"] is False

    def test_provider_without_permissions_model_has_no_missing_features(self) -> None:
        integration = self.create_provider_integration(
            provider="opsgenie", external_id="opsgenie:2", name="Team B", metadata={}
        )

        result = serialize(integration, self.user)

        assert result["missingFeatures"] is None

    def test_config_data_error_disables_integration(self) -> None:
        integration = self.create_provider_integration(
            provider="example", name="Example", external_id="example:1"
        )
        org_integration = self.create_organization_integration(
            organization_id=self.organization.id, integration_id=integration.id
        )

        with patch(
            "sentry.integrations.example.integration.ExampleIntegration.get_config_data",
            side_effect=ApiError("Unable to load configuration"),
        ):
            result = serialize(org_integration, self.user)

        assert result["status"] == "disabled"
        assert result["configData"] is None
        assert result["organizationId"] == self.organization.id

    def test_provider_without_installation(self) -> None:
        integration = self.create_provider_integration(
            provider="example", name="Example", external_id="example:1"
        )
        org_integration = self.create_organization_integration(
            organization_id=self.organization.id,
            integration_id=integration.id,
            config={"setting": "value"},
        )

        with patch(
            "sentry.integrations.example.integration.ExampleIntegrationProvider.integration_cls",
            None,
        ):
            result = serialize(org_integration, self.user)

        assert result["configOrganization"] == []
        assert result["configData"] == {"setting": "value"}
