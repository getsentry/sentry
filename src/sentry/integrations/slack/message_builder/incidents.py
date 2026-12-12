from datetime import datetime

from sentry.integrations.slack.message_builder.types import (
    SLACK_URL_FORMAT,
)
from sentry.integrations.slack.utils.escape import escape_slack_text


def get_started_at(timestamp: datetime | None) -> str:
    if timestamp is None:
        return ""
    return "<!date^{:.0f}^Started: {} at {} | Sentry Incident>".format(
        timestamp.timestamp(), "{date_pretty}", "{time}"
    )


def get_workflow_footer(workflow_name: str, workflow_link: str) -> str:
    # Slack has no escape for "|" inside <url|text>, so a pipe in the name would end the link
    # label early. Swap it for a lookalike character instead.
    text = escape_slack_text(workflow_name).replace("|", "\u2223")
    return f"Alert: {SLACK_URL_FORMAT.format(text=text, url=workflow_link)}"
