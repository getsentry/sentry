import logging
import uuid
from collections.abc import Callable, Mapping
from typing import Any

import meteorjson as orjson
from sentry_relay.processing import parse_release

from sentry.integrations.slack.utils.escape import escape_slack_text
from sentry.models.activity import Activity
from sentry.models.pullrequest import PullRequest
from sentry.models.repository import Repository
from sentry.notifications.platform.templates.activity.base import get_assignee_str
from sentry.types.activity import ActivityType
from sentry.users.services.user.service import user_service
from sentry.utils import metrics

_default_logger = logging.getLogger(__name__)


class _ExternalIssueCreatedActivity:
    """
    Class responsible for helping derive data from a specific activity type
    """

    _NO_PROVIDER_KEY_METRICS = "sentry.integrations.slack.tasks.activity_notifications.external_issue_created_activity.missing_provider"
    _NO_LINK_KEY_METRICS = "sentry.integrations.slack.tasks.activity_notifications.external_issue_created_activity.missing_link"
    _NO_LABEL_KEY_METRICS = "sentry.integrations.slack.tasks.activity_notifications.external_issue_created_activity.missing_label"

    DEFAULT_PROVIDER_FALLBACK_TEXT = "external provider"
    _PROVIDER_KEY = "provider"
    _TICKET_KEY = "label"
    _URL_KEY = "location"

    def __init__(self, activity: Activity) -> None:
        try:
            activity_type: ActivityType = ActivityType(activity.type)
        except ValueError as err:
            _default_logger.info(
                "there was an error trying to get activity type, assuming activity is unsupported",
                exc_info=err,
                extra={
                    "error": str(err),
                    "activity_id": activity.id,
                    "activity_type_raw": activity.type,
                },
            )
            raise

        if activity_type != ActivityType.CREATE_ISSUE:
            _default_logger.info(
                "tried to use external issue creator for an improper activity type",
                extra={
                    "activity_id": activity.id,
                    "activity_type_raw": activity.type,
                    "activity_type": activity_type,
                },
            )

            raise Exception(f"Activity type {activity_type} is incorrect")
        self._activity: Activity = activity

    def get_link(self) -> str:
        """
        Returns the link to where the issue was created in the external provider.
        """
        link = self._activity.data.get(self._URL_KEY, None)
        if not link:
            metrics.incr(
                self._NO_LINK_KEY_METRICS,
                sample_rate=1.0,
            )

            _default_logger.info(
                "Activity does not have a url key, using fallback",
                extra={
                    "activity_id": self._activity.id,
                },
            )
            link = ""
        return link

    def get_provider(self) -> str:
        """
        Returns the provider of the activity for where the issue was created.
        Returns the value in lowercase to provider consistent value.
        If key is not found, or value is empty, uses the fallback value.
        """
        provider = self._activity.data.get(self._PROVIDER_KEY, None)
        if not provider:
            metrics.incr(
                self._NO_PROVIDER_KEY_METRICS,
                sample_rate=1.0,
            )
            _default_logger.info(
                "Activity does not have a provider key, using fallback",
                extra={
                    "activity_id": self._activity.id,
                },
            )
            provider = self.DEFAULT_PROVIDER_FALLBACK_TEXT

        return provider.lower()

    def get_ticket_number(self) -> str:
        """
        Returns the ticket number for the issue that was created on the external provider.
        """
        ticket_number = self._activity.data.get(self._TICKET_KEY, None)
        if not ticket_number:
            metrics.incr(
                self._NO_LABEL_KEY_METRICS,
                sample_rate=1.0,
            )
            _default_logger.info(
                "Activity does not have a label key, using fallback",
                extra={
                    "activity_id": self._activity.id,
                },
            )
            ticket_number = ""

        return ticket_number

    def get_formatted_provider_name(self) -> str:
        # Make sure to make the proper noun have correct capitalization
        # I.e. github -> GitHub, jira -> Jira
        # Special cases like github -> GitHub are implemented in their overriden classes
        return self.get_provider().capitalize()


class _AsanaExternalIssueCreatedActivity(_ExternalIssueCreatedActivity):
    """
    Override class for Asana as, at this time, the label, or ticket number, does not exist and has to be derived.
    If plausible, this could be removed if the activity object itself properly has the correct data, but side effects
    for that change are not yet known.
    """

    _DEFAULT_ASANA_LABEL_VALUE = "Asana Issue"

    def get_ticket_number(self) -> str:
        # Try to use the base logic if it works as a just in-case
        stored_value = super().get_ticket_number()
        if stored_value != "" and stored_value != self._DEFAULT_ASANA_LABEL_VALUE:
            return stored_value

        link = self.get_link()
        if not link:
            return ""

        # Remove any trailing slashes
        if link.endswith("/"):
            link = link[:-1]

        # Split the URL by "/"
        parts = link.split("/")

        # Get the last part
        last_part = parts[-1]

        return last_part


class _GithubExternalIssueCreatedActivity(_ExternalIssueCreatedActivity):
    """
    Override class for Github, as the provider name that we want to display should be GitHub, not "Github"
    """

    def get_formatted_provider_name(self) -> str:
        return "GitHub"


_activity_classes = {
    "asana": _AsanaExternalIssueCreatedActivity,
    "github": _GithubExternalIssueCreatedActivity,
}


def _external_issue_activity_factory(activity: Activity) -> _ExternalIssueCreatedActivity:
    """
    Returns the correct ExternalIssueCreatedActivity class based on the provider.
    All classes have the same interface, the method for one is simply modified for its use case.
    """

    base_activity = _ExternalIssueCreatedActivity(activity=activity)
    provider = base_activity.get_provider()

    ActivityClass = _activity_classes.get(provider, None)
    return ActivityClass(activity=activity) if ActivityClass else base_activity


def _describe_external_issue(activity: Activity) -> tuple[str, Mapping[str, Any]]:
    external_issue = _external_issue_activity_factory(activity=activity)

    provider = external_issue.get_provider()
    # Use proper grammar, so use "an" if it's "external provider" and "a" if it's a regular name
    if provider == external_issue.DEFAULT_PROVIDER_FALLBACK_TEXT:
        base_template = "an "
    else:
        base_template = "a "
        provider = external_issue.get_formatted_provider_name()
    base_template += "{provider} issue"

    ticket_number = external_issue.get_ticket_number()
    if ticket_number:
        base_template += " {ticket}"

    link = external_issue.get_link()
    if link:
        base_template = "<{link}|" + base_template + ">"

    # Template should look something like "{author} created <{link}| a/an {provider} issue {ticket}>"
    if activity.data.get("new", True):
        base_template = "{author} created " + base_template
    else:
        base_template = "{author} linked " + base_template

    return base_template, {
        "provider": escape_slack_text(provider),
        "ticket": escape_slack_text(ticket_number),
        "link": link,
    }


def _describe_assigned(activity: Activity) -> tuple[str, Mapping[str, Any]]:
    assert activity.group is not None
    return (
        "{author} assigned {an issue} to {assignee}",
        {"assignee": escape_slack_text(get_assignee_str(activity, activity.group.organization))},
    )


def _get_pull_request_url(activity: Activity) -> str | None:
    try:
        pull_request = PullRequest.objects.get(
            id=activity.data.get("pull_request"), organization_id=activity.project.organization_id
        )
        return pull_request.get_external_url()
    except (PullRequest.DoesNotExist, Repository.DoesNotExist):
        return None


def _describe_resolved_in_pull_request(activity: Activity) -> tuple[str, Mapping[str, Any]]:
    pull_request_url = _get_pull_request_url(activity)
    if pull_request_url:
        return (
            "{author} made a <{pull_request_url}| pull request> that will resolve {an issue}",
            {"pull_request_url": pull_request_url},
        )
    return "{author} made a pull request that will resolve {an issue}", {}


def _parse_version(activity: Activity) -> str:
    return escape_slack_text(
        parse_release(activity.data.get("version", ""), json_loads=orjson.loads)["description"]
    )


def _describe_resolved_in_release(activity: Activity) -> tuple[str, Mapping[str, Any]]:
    if activity.data.get("version"):
        return (
            "{author} marked {an issue} as resolved in {version}",
            {"version": _parse_version(activity)},
        )
    return "{author} marked {an issue} as resolved in an upcoming release", {}


def _describe_regression(activity: Activity) -> tuple[str, Mapping[str, Any]]:
    if activity.data.get("version"):
        return (
            "{author} marked {an issue} as a regression in {version}",
            {"version": _parse_version(activity)},
        )
    return "{author} marked {an issue} as a regression", {}


def _describe_escalating(activity: Activity) -> tuple[str, Mapping[str, Any]]:
    forecast = int(activity.data.get("forecast", 0))
    if forecast:
        return (
            "Sentry flagged this issue as escalating because over {forecast} {event} happened in an hour.",
            {"forecast": forecast, "event": "event" if forecast == 1 else "events"},
        )
    if activity.data.get("expired_snooze"):
        return (
            "Sentry flagged this issue as escalating because your archive condition has expired.",
            {},
        )
    return "Sentry flagged this issue as escalating.", {}


def _describe(template: str) -> Callable[[Activity], tuple[str, Mapping[str, Any]]]:
    return lambda activity: (template, {})


_DESCRIPTIONS: dict[int, Callable[[Activity], tuple[str, Mapping[str, Any]]]] = {
    ActivityType.ASSIGNED.value: _describe_assigned,
    ActivityType.UNASSIGNED.value: _describe("{author} unassigned {an issue}"),
    ActivityType.SET_RESOLVED.value: _describe("{author} marked {an issue} as resolved"),
    ActivityType.SET_RESOLVED_BY_AGE.value: _describe("{author} marked {an issue} as resolved"),
    ActivityType.SET_RESOLVED_IN_COMMIT.value: _describe(
        "{author} marked {an issue} as resolved in a commit"
    ),
    ActivityType.REFERENCED_IN_COMMIT.value: _describe(
        "{author} referenced {an issue} in a commit"
    ),
    ActivityType.SET_RESOLVED_IN_PULL_REQUEST.value: _describe_resolved_in_pull_request,
    ActivityType.SET_RESOLVED_IN_RELEASE.value: _describe_resolved_in_release,
    ActivityType.SET_REGRESSION.value: _describe_regression,
    ActivityType.SET_ESCALATING.value: _describe_escalating,
    ActivityType.SET_IGNORED.value: _describe("{author} archived {an issue}"),
    ActivityType.SET_UNRESOLVED.value: _describe("{author} unresolved {an issue}"),
    ActivityType.CREATE_ISSUE.value: _describe_external_issue,
}


def get_activity_thread_text(activity: Activity) -> str | None:
    """
    Returns the reply posted to an issue alert's Slack threads for an activity, or None if the
    activity type isn't supported.
    """
    describe = _DESCRIPTIONS.get(activity.type)
    if describe is None or activity.group is None:
        return None

    template, params = describe(activity)
    user = user_service.get_user(activity.user_id) if activity.user_id is not None else None
    group = activity.group
    issue = group.qualified_short_id or "an issue"
    if group.qualified_short_id:
        url = group.get_absolute_url(
            params={"referrer": "activity_notification", "notification_uuid": str(uuid.uuid4())}
        )
        issue = f"<{url}|{group.qualified_short_id}>"
    return template.format(
        **{
            "author": escape_slack_text(user.name or user.email) if user else "Sentry",
            "an issue": issue,
            **params,
        }
    )
