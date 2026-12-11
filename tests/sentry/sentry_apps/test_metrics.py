from sentry.sentry_apps.event_types import SentryAppEventType
from sentry.sentry_apps.metrics import SentryAppInteractionEvent, SentryAppInteractionType
from sentry.sentry_apps.models.sentry_app import SentryApp
from sentry.sentry_apps.services.app.model import RpcSentryApp
from sentry.sentry_apps.services.app.serial import serialize_sentry_app
from sentry.testutils.cases import TestCase
from sentry.testutils.silo import control_silo_test


@control_silo_test
class SentryAppInteractionEventMetricTagsTest(TestCase):
    def get_tags(self, sentry_app: SentryApp | RpcSentryApp | None) -> dict[str, str]:
        event = SentryAppInteractionEvent(
            operation_type=SentryAppInteractionType.SEND_WEBHOOK,
            event_type=SentryAppEventType.ISSUE_CREATED,
            sentry_app=sentry_app,
        )
        return dict(event.get_metric_tags())

    def test_published_app_is_tagged_with_slug(self) -> None:
        sentry_app = self.create_sentry_app(name="Published App", published=True)

        assert self.get_tags(sentry_app)["sentry_app_slug"] == sentry_app.slug
        assert self.get_tags(serialize_sentry_app(sentry_app))["sentry_app_slug"] == sentry_app.slug

    def test_unpublished_app_is_not_tagged(self) -> None:
        sentry_app = self.create_sentry_app(name="Unpublished App")

        assert "sentry_app_slug" not in self.get_tags(sentry_app)
        assert "sentry_app_slug" not in self.get_tags(serialize_sentry_app(sentry_app))

    def test_internal_app_is_not_tagged(self) -> None:
        sentry_app = self.create_internal_integration(
            name="Internal App", organization=self.organization
        )

        assert "sentry_app_slug" not in self.get_tags(sentry_app)

    def test_missing_app_is_not_tagged(self) -> None:
        assert self.get_tags(None) == {
            "operation_type": SentryAppInteractionType.SEND_WEBHOOK,
            "event_type": SentryAppEventType.ISSUE_CREATED,
        }
