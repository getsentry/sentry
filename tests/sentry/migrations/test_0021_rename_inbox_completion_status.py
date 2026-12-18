from datetime import date
from typing import Any

from django.db.migrations.state import StateApps

from sentry.testutils.cases import TestMigrations
from sentry.testutils.silo import control_silo_test


@control_silo_test
class RenameInboxCompletionStatusTest(TestMigrations):
    app = "notifications"
    connection = "control"
    run_until = date(2026, 12, 30)
    migrate_from = "0020_inboxitem_is_archived"
    migrate_to = "0021_rename_inbox_completion_status"

    def setup_before_migration(self, apps: StateApps) -> None:
        User = apps.get_model("sentry", "User")
        self.NotificationSettingOption = apps.get_model(
            "notifications", "NotificationSettingOption"
        )
        self.NotificationSettingProvider = apps.get_model(
            "notifications", "NotificationSettingProvider"
        )

        def add_option(user: Any, type: str, value: str) -> None:
            self.NotificationSettingOption.objects.create(
                scope_type="user", scope_identifier=user.id, user_id=user.id, type=type, value=value
            )

        self.old_only = User.objects.create(username="old-only", email="a@example.com")
        add_option(self.old_only, "inboxCompletionStatus", "never")
        self.NotificationSettingProvider.objects.create(
            scope_type="user",
            scope_identifier=self.old_only.id,
            user_id=self.old_only.id,
            type="inboxCompletionStatus",
            provider="slack",
            value="never",
        )

        self.both = User.objects.create(username="both", email="b@example.com")
        add_option(self.both, "inboxCompletionStatus", "never")
        add_option(self.both, "inboxInvestigations", "always")

        self.other = User.objects.create(username="other", email="c@example.com")
        add_option(self.other, "inboxMentions", "never")

    def _options(self, user: Any) -> dict[str, str]:
        return dict(
            self.NotificationSettingOption.objects.filter(user_id=user.id).values_list(
                "type", "value"
            )
        )

    def test_rename(self) -> None:
        with self.subTest("renames the old setting"):
            assert self._options(self.old_only) == {"inboxInvestigations": "never"}
            assert list(
                self.NotificationSettingProvider.objects.filter(
                    user_id=self.old_only.id
                ).values_list("type", "provider", "value")
            ) == [("inboxInvestigations", "slack", "never")]

        with self.subTest("keeps an already saved new setting"):
            assert self._options(self.both) == {"inboxInvestigations": "always"}

        with self.subTest("leaves other settings alone"):
            assert self._options(self.other) == {"inboxMentions": "never"}
