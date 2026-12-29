from __future__ import annotations

from typing import Any, cast

from sentry.incidents.typings.metric_detector import (
    AlertContext,
    MetricIssueContext,
    OpenPeriodContext,
)
from sentry.integrations.metric_alerts import (
    AttachmentInfo,
    get_status_text,
    incident_attachment_info,
)
from sentry.integrations.msteams.card_builder.block import AdaptiveCard
from sentry.models.group import GroupStatus
from sentry.notifications.platform.msteams.provider import MSTeamsNotificationProvider
from sentry.notifications.platform.msteams.renderers.metric_alert import (
    MSTeamsMetricAlertRenderer,
)
from sentry.notifications.platform.templates.metric_alert import MetricAlertNotificationData
from sentry.notifications.platform.tracking import (
    TRACKING_KILLSWITCH_OPTION_KEY,
    NotificationLinkDecorator,
)
from sentry.notifications.platform.types import (
    NotificationProviderKey,
    NotificationRenderedTemplate,
    NotificationSource,
)
from sentry.testutils.helpers.options import override_options
from sentry.workflow_engine.types import DetectorPriorityLevel
from tests.sentry.notifications.notification_action.test_metric_alert_registry_handlers import (
    MetricAlertHandlerBase,
)

NOTIFICATION_UUID = "a1b2c3d4-e5f6-7890-abcd-ef1234567890"


@override_options({TRACKING_KILLSWITCH_OPTION_KEY: [NotificationSource.METRIC_ALERT]})
class MSTeamsMetricAlertRendererTest(MetricAlertHandlerBase):
    def build_contexts(
        self, priority: DetectorPriorityLevel
    ) -> tuple[AlertContext, MetricIssueContext, OpenPeriodContext]:
        alert_context = AlertContext.from_workflow_engine_models(
            self.detector, self.evidence_data, self.group.status, priority
        )
        metric_issue_context = MetricIssueContext.from_group_event(
            self.group, self.evidence_data, priority
        )
        open_period_context = OpenPeriodContext.from_group(self.group)
        return alert_context, metric_issue_context, open_period_context

    def render_card(
        self,
        alert_context: AlertContext,
        metric_issue_context: MetricIssueContext,
        open_period_context: OpenPeriodContext,
    ) -> tuple[AdaptiveCard, AttachmentInfo]:
        attachment_info = incident_attachment_info(
            organization=self.organization,
            alert_context=alert_context,
            metric_issue_context=metric_issue_context,
            notification_uuid=NOTIFICATION_UUID,
            referrer="metric_alert_msteams",
        )
        data = MetricAlertNotificationData(
            group_id=metric_issue_context.id,
            organization_id=self.organization.id,
            notification_uuid=NOTIFICATION_UUID,
            action_id=1,
            open_period_context=open_period_context,
            new_status=metric_issue_context.new_status.value,
            title=attachment_info["title"],
            title_link=attachment_info["title_link"],
            text=attachment_info["text"],
        )
        assert MSTeamsNotificationProvider.get_renderer(data=data) is MSTeamsMetricAlertRenderer
        card = MSTeamsMetricAlertRenderer.render(
            data=data,
            rendered_template=NotificationRenderedTemplate(subject="Metric Alert", body=[]),
            link_decorator=NotificationLinkDecorator(
                data=data, provider=NotificationProviderKey.MSTEAMS
            ),
        )
        return card, attachment_info

    def assert_card(
        self, priority: DetectorPriorityLevel, expected_status: str, expected_style: str
    ) -> None:
        alert_context, metric_issue_context, open_period_context = self.build_contexts(priority)
        assert get_status_text(metric_issue_context.new_status) == expected_status

        card, attachment_info = self.render_card(
            alert_context, metric_issue_context, open_period_context
        )
        column_set = cast(Any, card["body"][0])
        status_column, content_column = column_set["columns"]
        title_block, text_block, footer = content_column["items"][0]["items"]
        logo_column, footer_text_column = footer["columns"]

        assert status_column["style"] == expected_style
        assert title_block["text"] == (
            f"[{attachment_info['title']}]({attachment_info['title_link']})"
        )
        assert text_block["text"] == attachment_info["text"]
        assert logo_column["items"][0]["url"] == attachment_info["logo_url"]
        assert footer_text_column["items"][0]["text"] == (
            f"Sentry Incident | {open_period_context.date_started.strftime('%b %d')}"
        )

    def test_critical(self) -> None:
        self.assert_card(DetectorPriorityLevel.HIGH, "Critical", "attention")

    def test_warning(self) -> None:
        self.assert_card(DetectorPriorityLevel.MEDIUM, "Warning", "warning")

    def test_resolved(self) -> None:
        self.group.update(status=GroupStatus.RESOLVED, substatus=None)
        self.assert_card(DetectorPriorityLevel.OK, "Resolved", "good")

    def test_anomaly_detection_feature(self) -> None:
        with self.feature("organizations:anomaly-detection-alerts"):
            self.assert_card(DetectorPriorityLevel.HIGH, "Critical", "attention")
