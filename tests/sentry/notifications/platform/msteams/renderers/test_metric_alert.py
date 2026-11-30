from __future__ import annotations

from typing import Literal

from sentry.incidents.typings.metric_detector import (
    AlertContext,
    MetricIssueContext,
    OpenPeriodContext,
)
from sentry.integrations.metric_alerts import get_status_text, incident_attachment_info
from sentry.integrations.msteams.card_builder.block import (
    AdaptiveCard,
    ColumnWidth,
    ImageSize,
    TextWeight,
)
from sentry.models.group import GroupStatus
from sentry.notifications.platform.msteams.provider import MSTeamsNotificationProvider
from sentry.notifications.platform.msteams.renderers.metric_alert import (
    MSTeamsMetricAlertRenderer,
)
from sentry.notifications.platform.templates.metric_alert import MetricAlertNotificationData
from sentry.notifications.platform.tracking import NotificationLinkDecorator
from sentry.notifications.platform.types import (
    NotificationProviderKey,
    NotificationRenderedTemplate,
)
from sentry.workflow_engine.types import DetectorPriorityLevel
from tests.sentry.notifications.notification_action.test_metric_alert_registry_handlers import (
    MetricAlertHandlerBase,
)

NOTIFICATION_UUID = "a1b2c3d4-e5f6-7890-abcd-ef1234567890"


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

    def expected_card(
        self,
        alert_context: AlertContext,
        metric_issue_context: MetricIssueContext,
        open_period_context: OpenPeriodContext,
    ) -> AdaptiveCard:
        data = incident_attachment_info(
            organization=self.organization,
            alert_context=alert_context,
            metric_issue_context=metric_issue_context,
            notification_uuid=NOTIFICATION_UUID,
            referrer="metric_alert_msteams",
        )
        colors: dict[str, Literal["good", "warning", "attention"]] = {
            "Resolved": "good",
            "Warning": "warning",
            "Critical": "attention",
        }
        date_started = open_period_context.date_started
        return {
            "type": "AdaptiveCard",
            "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
            "version": "1.2",
            "body": [
                {
                    "type": "ColumnSet",
                    "columns": [
                        {
                            "type": "Column",
                            "style": colors[data["status"]],
                            "items": [],
                            "width": "20px",
                        },
                        {
                            "type": "Column",
                            "items": [
                                {
                                    "type": "Container",
                                    "items": [
                                        {
                                            "type": "TextBlock",
                                            "text": f"[{data['title']}]({data['title_link']})",
                                            "fontType": "Default",
                                            "weight": TextWeight.BOLDER,
                                        },
                                        {
                                            "type": "TextBlock",
                                            "text": data["text"],
                                            "isSubtle": True,
                                        },
                                        {
                                            "type": "ColumnSet",
                                            "columns": [
                                                {
                                                    "type": "Column",
                                                    "items": [
                                                        {
                                                            "type": "Image",
                                                            "url": data["logo_url"],
                                                            "size": ImageSize.SMALL,
                                                            "width": "20px",
                                                        }
                                                    ],
                                                    "width": ColumnWidth.AUTO,
                                                },
                                                {
                                                    "type": "Column",
                                                    "items": [
                                                        {
                                                            "type": "TextBlock",
                                                            "spacing": "None",
                                                            "text": "Sentry Incident | {}".format(
                                                                date_started.strftime("%b %d")
                                                            ),
                                                            "isSubtle": True,
                                                            "wrap": True,
                                                            "height": "stretch",
                                                        }
                                                    ],
                                                    "width": ColumnWidth.STRETCH,
                                                },
                                            ],
                                        },
                                    ],
                                }
                            ],
                            "width": ColumnWidth.STRETCH,
                        },
                    ],
                }
            ],
        }

    def platform_card(
        self,
        alert_context: AlertContext,
        metric_issue_context: MetricIssueContext,
        open_period_context: OpenPeriodContext,
    ) -> AdaptiveCard:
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
        return MSTeamsMetricAlertRenderer.render(
            data=data,
            rendered_template=NotificationRenderedTemplate(subject="Metric Alert", body=[]),
            link_decorator=NotificationLinkDecorator(
                data=data, provider=NotificationProviderKey.MSTEAMS
            ),
        )

    def assert_card(self, priority: DetectorPriorityLevel, expected_status: str) -> None:
        contexts = self.build_contexts(priority)
        assert get_status_text(contexts[1].new_status) == expected_status
        assert self.platform_card(*contexts) == self.expected_card(*contexts)

    def test_critical(self) -> None:
        self.assert_card(DetectorPriorityLevel.HIGH, "Critical")

    def test_warning(self) -> None:
        self.assert_card(DetectorPriorityLevel.MEDIUM, "Warning")

    def test_resolved(self) -> None:
        self.group.update(status=GroupStatus.RESOLVED, substatus=None)
        self.assert_card(DetectorPriorityLevel.OK, "Resolved")

    def test_anomaly_detection_feature(self) -> None:
        with self.feature("organizations:anomaly-detection-alerts"):
            self.assert_card(DetectorPriorityLevel.HIGH, "Critical")
