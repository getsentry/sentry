"""What started a notebook, for the list's Trigger column and its trigger filter.

Each trigger type states which notebooks it may claim as a filter on `Notebook`. Types are
checked in `TRIGGERS` order and the first whose condition holds claims the notebook, so the
response and the list filter both read one rule: `trigger_type()`. To add a type, add a
`NotebookTrigger` to `TRIGGERS` and its response to `NotebookTriggerResponse`.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections import defaultdict
from collections.abc import Mapping, Sequence
from typing import Annotated, ClassVar, Literal, TypedDict

from django.contrib.auth.models import AnonymousUser
from django.db.models import (
    Case,
    CharField,
    Exists,
    F,
    OuterRef,
    Q,
    QuerySet,
    Subquery,
    Value,
    When,
)
from django.db.models.fields.json import KT
from django.db.models.functions import Coalesce

from sentry.apidocs.descriptions import ApiDescription
from sentry.notebooks.models import Notebook, NotebookSourceType, StartingAutomation
from sentry.seer.models.workflow import SeerWorkflowConfig
from sentry.seer_workflow_outputs.models import SeerWorkflowOutputLink
from sentry.users.api.serializers.user import UserSerializerResponse
from sentry.users.models.user import User
from sentry.users.services.user.model import RpcUser
from sentry.users.services.user.serial import serialize_generic_user
from sentry.users.services.user.service import user_service
from sentry.workflow_engine.models import Detector


class NotebookUserTriggerResponse(TypedDict):
    type: Annotated[Literal["user"], ApiDescription("A user started the notebook")]
    user: Annotated[UserSerializerResponse, ApiDescription("The user who started it")]


class NotebookTriggerAutomationResponse(TypedDict):
    id: Annotated[str, ApiDescription("The ID of the automation")]
    name: Annotated[
        str | None,
        ApiDescription(
            "The automation's name, if it has one. Once the automation is deleted, the name it had when it started the notebook"
        ),
    ]
    strategy: Annotated[str, ApiDescription("The automation's strategy")]
    isDeleted: Annotated[
        bool, ApiDescription("Whether the automation and its runs have been deleted")
    ]


class NotebookAutomationTriggerResponse(TypedDict):
    type: Annotated[Literal["automation"], ApiDescription("An automation started the notebook")]
    automation: Annotated[
        NotebookTriggerAutomationResponse, ApiDescription("The automation that started it")
    ]
    runId: Annotated[str, ApiDescription("The ID of the automation run that started it")]


class NotebookTriggerDetectorResponse(TypedDict):
    id: Annotated[str, ApiDescription("The ID of the detector")]
    name: Annotated[
        str | None, ApiDescription("The detector's name, or null once the detector is deleted")
    ]
    type: Annotated[
        str | None,
        ApiDescription(
            "The detector's type, such as anomaly_detection, or null once the detector is deleted"
        ),
    ]


class NotebookDetectorTriggerResponse(TypedDict):
    type: Annotated[Literal["detector"], ApiDescription("A detector started the notebook")]
    detector: Annotated[
        NotebookTriggerDetectorResponse, ApiDescription("The detector whose trigger started it")
    ]


NotebookTriggerResponse = (
    NotebookUserTriggerResponse
    | NotebookAutomationTriggerResponse
    | NotebookDetectorTriggerResponse
)


class NotebookTrigger(ABC):
    type: ClassVar[str]

    @abstractmethod
    def condition(self) -> Q:
        """The notebooks this trigger may claim, unless an earlier trigger claims them."""

    @abstractmethod
    def serialize_many(
        self, notebooks: Sequence[Notebook], user: User | RpcUser | AnonymousUser
    ) -> Mapping[int, NotebookTriggerResponse]:
        """Responses for notebooks this trigger claimed. One it can't describe gets none."""


class UserTrigger(NotebookTrigger):
    type = "user"

    def condition(self) -> Q:
        return Q(created_by_id__isnull=False)

    def serialize_many(
        self, notebooks: Sequence[Notebook], user: User | RpcUser | AnonymousUser
    ) -> Mapping[int, NotebookTriggerResponse]:
        creators = {
            creator["id"]: creator
            for creator in user_service.serialize_many(
                filter={"user_ids": list({notebook.created_by_id for notebook in notebooks})},
                as_user=serialize_generic_user(user),
            )
        }
        return {
            notebook.id: {"type": "user", "user": creators[str(notebook.created_by_id)]}
            for notebook in notebooks
            if str(notebook.created_by_id) in creators
        }


class AutomationTrigger(NotebookTrigger):
    """
    A run saves a copy of its automation on each notebook it starts, which outlives the
    automation. Notebooks from before that have only their output links. An automation creates
    its notebook as its config's service account and later runs only reuse it, so the earliest
    link from that account's config is the run that started it. A link from any other config
    is a reuse of a notebook something else started.
    """

    type = "automation"

    @staticmethod
    def starting_links() -> QuerySet[SeerWorkflowOutputLink]:
        return SeerWorkflowOutputLink.objects.filter(
            notebook_id=OuterRef("id"),
            execution__run__organization_id=OuterRef("organization_id"),
            execution__run__workflow_config__isnull=False,
            execution__run__workflow_config__service_account_id=OuterRef(
                "created_by_service_account_id"
            ),
        )

    def condition(self) -> Q:
        return Q(started_by_automation__isnull=False) | Q(Exists(self.starting_links()))

    @classmethod
    def strategy(cls) -> Coalesce:
        """The strategy of the automation that started the notebook, if one did."""
        return Coalesce(
            KT("started_by_automation__strategy"),
            Subquery(
                cls.starting_links()
                .order_by("id")
                .values("execution__run__workflow_config__strategy")[:1]
            ),
            output_field=CharField(),
        )

    def serialize_many(
        self, notebooks: Sequence[Notebook], user: User | RpcUser | AnonymousUser
    ) -> Mapping[int, NotebookTriggerResponse]:
        started: dict[int, StartingAutomation] = {}
        unsaved = []
        for notebook in notebooks:
            if notebook.started_by_automation is None:
                unsaved.append(notebook.id)
            else:
                started[notebook.id] = notebook.started_by_automation
        for notebook_id, run_id, config_id, strategy in (
            SeerWorkflowOutputLink.objects.filter(
                notebook_id__in=unsaved,
                execution__run__workflow_config__isnull=False,
                execution__run__organization_id=F("notebook__organization_id"),
                notebook__created_by_service_account_id=F(
                    "execution__run__workflow_config__service_account_id"
                ),
            )
            .order_by("id")
            .values_list(
                "notebook_id",
                "execution__run_id",
                "execution__run__workflow_config_id",
                "execution__run__workflow_config__strategy",
            )
        ):
            started.setdefault(
                notebook_id,
                {"id": config_id, "name": None, "strategy": strategy, "runId": run_id},
            )
        # The automation may have been renamed since, so prefer its current name.
        current_names = dict(
            SeerWorkflowConfig.objects.filter(
                id__in={automation["id"] for automation in started.values()},
                organization_id__in={notebook.organization_id for notebook in notebooks},
            ).values_list("id", "backing_workflow__name")
        )
        return {
            notebook_id: {
                "type": "automation",
                "automation": {
                    "id": str(automation["id"]),
                    "name": current_names.get(automation["id"]) or automation["name"],
                    "strategy": automation["strategy"],
                    "isDeleted": automation["id"] not in current_names,
                },
                "runId": str(automation["runId"]),
            }
            for notebook_id, automation in started.items()
        }


class DetectorTrigger(NotebookTrigger):
    """A detector notebook's source names the detector whose trigger started it."""

    type = "detector"

    def condition(self) -> Q:
        return Q(source_type=NotebookSourceType.DETECTOR)

    def serialize_many(
        self, notebooks: Sequence[Notebook], user: User | RpcUser | AnonymousUser
    ) -> Mapping[int, NotebookTriggerResponse]:
        detector_ids = {
            notebook.id: detector_id
            for notebook in notebooks
            if isinstance(detector_id := notebook.source.get("ref", {}).get("detectorId"), int)
        }
        detectors = {
            (detector_id, organization_id): (name, detector_type)
            for detector_id, organization_id, name, detector_type in Detector.objects.filter(
                id__in=set(detector_ids.values())
            ).values_list("id", "project__organization_id", "name", "type")
        }
        triggers: dict[int, NotebookTriggerResponse] = {}
        for notebook in notebooks:
            if notebook.id not in detector_ids:
                continue
            detector_id = detector_ids[notebook.id]
            name, detector_type = detectors.get(
                (detector_id, notebook.organization_id), (None, None)
            )
            triggers[notebook.id] = {
                "type": "detector",
                "detector": {"id": str(detector_id), "name": name, "type": detector_type},
            }
        return triggers


TRIGGERS: tuple[NotebookTrigger, ...] = (UserTrigger(), AutomationTrigger(), DetectorTrigger())
TRIGGER_TYPES = tuple(trigger.type for trigger in TRIGGERS)


def trigger_type() -> Case:
    """The type of the trigger that claims each notebook, or null when none does."""
    return Case(
        *(When(trigger.condition(), then=Value(trigger.type)) for trigger in TRIGGERS),
        default=None,
        output_field=CharField(),
    )


def serialize_triggers(
    notebooks: Sequence[Notebook], user: User | RpcUser | AnonymousUser
) -> dict[int, NotebookTriggerResponse]:
    claimed: dict[str, list[Notebook]] = defaultdict(list)
    by_id = {notebook.id: notebook for notebook in notebooks}
    for notebook_id, claimed_type in (
        Notebook.objects.filter(id__in=by_id)
        .annotate(trigger_type=trigger_type())
        .filter(trigger_type__isnull=False)
        .values_list("id", "trigger_type")
    ):
        claimed[claimed_type].append(by_id[notebook_id])
    triggers: dict[int, NotebookTriggerResponse] = {}
    for trigger in TRIGGERS:
        if claimed[trigger.type]:
            triggers.update(trigger.serialize_many(claimed[trigger.type], user))
    return triggers
