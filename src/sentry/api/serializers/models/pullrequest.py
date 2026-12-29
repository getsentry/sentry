from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Annotated, Literal, TypedDict, cast

from django.contrib.auth.models import AnonymousUser
from django.db.models import Prefetch, prefetch_related_objects

from sentry.api.serializers import Serializer, register, serialize
from sentry.api.serializers.models.release import get_users_for_authors
from sentry.api.serializers.models.repository import RepositorySerializerResponse
from sentry.api.serializers.release_details_types import Author, EmptyAuthor
from sentry.apidocs.descriptions import ApiDescription
from sentry.integrations.source_code_management.status_check import (
    AggregateChecksStatus,
    AggregateReviewStatus,
    PullRequestStatusResult,
)
from sentry.models.commitauthor import CommitAuthor
from sentry.models.pullrequest import (
    PullRequest,
    PullRequestAttribution,
    PullRequestAttributionSignalType,
    PullRequestLifecycleState,
)
from sentry.models.repository import Repository
from sentry.pr_metrics.attribution import is_seer_attribution
from sentry.users.models.user import User
from sentry.users.services.user.model import RpcUser

PullRequestStatus = Literal["merged", "open", "closed", "draft", "unknown"]


def get_stored_pull_request_status(pull_request: PullRequest) -> PullRequestStatus | None:
    if pull_request.state == PullRequestLifecycleState.MERGED:
        return "merged"
    if pull_request.state == PullRequestLifecycleState.CLOSED:
        return "closed"
    if pull_request.draft is True:
        return "draft"
    # `draft` is nullable for older rows, so only trust `open` when we know the PR
    # is not a draft.
    if pull_request.state == PullRequestLifecycleState.OPEN and pull_request.draft is False:
        return "open"
    return None


class PullRequestSerializerResponse(TypedDict):
    id: Annotated[str, ApiDescription("Number or key of the pull request in the provider")]
    title: Annotated[str | None, ApiDescription("Title of the pull request")]
    message: Annotated[str | None, ApiDescription("Description of the pull request")]
    dateCreated: Annotated[
        datetime, ApiDescription("When Sentry recorded the pull request (ISO 8601)")
    ]
    mergedAt: Annotated[
        datetime | None,
        ApiDescription("When the pull request was merged (ISO 8601). Null when it isn't merged"),
    ]
    status: Annotated[
        PullRequestStatus | None,
        ApiDescription(
            "State of the pull request: merged, open, closed, draft or unknown. Null when not known"
        ),
    ]
    repository: Annotated[
        RepositorySerializerResponse, ApiDescription("Repository of the pull request")
    ]
    author: Annotated[
        Author | EmptyAuthor,
        ApiDescription("Author of the pull request, or an empty object when it has none"),
    ]
    externalUrl: Annotated[
        str | None,
        ApiDescription(
            "URL of the pull request in the provider, or null when the provider can't build one"
        ),
    ]


LinkedPullRequestAttributionAgent = Literal["cursor", "github_copilot", "claude_code", "unknown"]


class LinkedPullRequestSeerAttributionResponse(TypedDict):
    type: Literal["seer"]
    id: Literal["seer"]
    agent: LinkedPullRequestAttributionAgent | None


LinkedPullRequestAttributionResponse = LinkedPullRequestSeerAttributionResponse


DELEGATED_AGENT_BY_SIGNAL_TYPE: dict[str, LinkedPullRequestAttributionAgent] = {
    PullRequestAttributionSignalType.SEER_DELEGATED_CURSOR: "cursor",
    PullRequestAttributionSignalType.SEER_DELEGATED_GITHUB_COPILOT: "github_copilot",
    PullRequestAttributionSignalType.SEER_DELEGATED_CLAUDE_CODE: "claude_code",
    PullRequestAttributionSignalType.SEER_DELEGATED_UNKNOWN: "unknown",
}


class LinkedPullRequestResponse(PullRequestSerializerResponse):
    attribution: LinkedPullRequestAttributionResponse | None
    dateLinked: datetime
    checksStatus: AggregateChecksStatus | None
    reviewStatus: AggregateReviewStatus | None


def get_users_for_pull_requests(
    item_list: Sequence[PullRequest], user: User | RpcUser | AnonymousUser | None = None
) -> Mapping[str, Author]:
    authors = list(
        CommitAuthor.objects.filter(id__in=[i.author_id for i in item_list if i.author_id])
    )

    if authors:
        org_ids = {item.organization_id for item in item_list}
        if len(org_ids) == 1:
            return get_users_for_authors(organization_id=org_ids.pop(), authors=authors, user=user)
    return {}


@register(PullRequest)
class PullRequestSerializer(Serializer[PullRequestSerializerResponse]):
    def get_attrs(
        self,
        item_list: Sequence[PullRequest],
        user: User | RpcUser | AnonymousUser,
        **kwargs: object,
    ) -> dict[PullRequest, dict[str, object]]:
        users_by_author = get_users_for_pull_requests(item_list, user)
        repositories = list(Repository.objects.filter(id__in=[c.repository_id for c in item_list]))
        repository_map = {repository.id: repository for repository in repositories}
        serialized_repos = {r["id"]: r for r in serialize(repositories, user)}

        result: dict[PullRequest, dict[str, object]] = {}
        for item in item_list:
            repository_id = str(item.repository_id)
            external_url: str | None = ""
            if repository := repository_map.get(item.repository_id):
                external_url = item.get_external_url(repository)
            result[item] = {
                "repository": serialized_repos.get(repository_id, {}),
                "external_url": external_url,
                "user": users_by_author.get(str(item.author_id), {}) if item.author_id else {},
            }

        return result

    def serialize(
        self,
        obj: PullRequest,
        attrs: Mapping[str, object],
        user: User | RpcUser | AnonymousUser,
        **kwargs: object,
    ) -> PullRequestSerializerResponse:
        return {
            "id": obj.key,
            "title": obj.title,
            "message": obj.message,
            "dateCreated": obj.date_added,
            "mergedAt": obj.merged_at,
            "status": get_stored_pull_request_status(obj),
            "repository": cast(RepositorySerializerResponse, attrs["repository"]),
            "author": cast(Author | EmptyAuthor, attrs["user"]),
            "externalUrl": cast(str | None, attrs["external_url"]),
        }


def _serialize_attribution(
    attributions: Sequence[PullRequestAttribution],
) -> LinkedPullRequestAttributionResponse | None:
    signal_types = {attribution.signal_type for attribution in attributions}
    for signal_type, agent in DELEGATED_AGENT_BY_SIGNAL_TYPE.items():
        if signal_type in signal_types:
            return {
                "type": "seer",
                "id": "seer",
                "agent": agent,
            }

    if not any(is_seer_attribution(attribution) for attribution in attributions):
        return None

    return {
        "type": "seer",
        "id": "seer",
        "agent": None,
    }


class LinkedPullRequestSerializer(PullRequestSerializer):
    """Serialize a pull request linked to a group.

    The caller passes in the linked-at timestamp, status, and provider-reported checks
    and review; this serializer maps them, along with the PR's Seer attribution, into
    the response shape.
    """

    def __init__(
        self,
        *,
        date_linked_by_pr_id: Mapping[int, datetime],
        status_by_pr_id: Mapping[int, PullRequestStatus],
        checks_and_review_by_pr_id: Mapping[int, PullRequestStatusResult],
    ) -> None:
        self.date_linked_by_pr_id = date_linked_by_pr_id
        self.status_by_pr_id = status_by_pr_id
        self.checks_and_review_by_pr_id = checks_and_review_by_pr_id

    def get_attrs(
        self,
        item_list: Sequence[PullRequest],
        user: User | RpcUser | AnonymousUser,
        **kwargs: object,
    ) -> dict[PullRequest, dict[str, object]]:
        attrs = super().get_attrs(item_list, user)
        prefetch_related_objects(
            item_list,
            Prefetch(
                "pullrequestattribution_set",
                queryset=PullRequestAttribution.objects.filter(is_valid=True),
                to_attr="valid_attributions",
            ),
        )
        for item in item_list:
            attributions: Sequence[PullRequestAttribution] = getattr(item, "valid_attributions")
            attrs[item]["attribution"] = _serialize_attribution(attributions)
        return attrs

    def serialize(
        self,
        obj: PullRequest,
        attrs: Mapping[str, object],
        user: User | RpcUser | AnonymousUser,
        **kwargs: object,
    ) -> LinkedPullRequestResponse:
        checks_and_review = self.checks_and_review_by_pr_id.get(obj.id, PullRequestStatusResult())
        return {
            **super().serialize(obj, attrs, user, **kwargs),
            "attribution": cast(LinkedPullRequestAttributionResponse | None, attrs["attribution"]),
            "dateLinked": self.date_linked_by_pr_id[obj.id],
            "status": self.status_by_pr_id[obj.id],
            "checksStatus": checks_and_review.checks,
            "reviewStatus": checks_and_review.review,
        }
