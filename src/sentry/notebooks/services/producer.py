from __future__ import annotations

import abc
from collections.abc import Iterable, Mapping, Sequence
from typing import TYPE_CHECKING, ClassVar, Union
from uuid import UUID

from sentry.notebooks.models import Notebook, NotebookActionRequest
from sentry.notebooks.services.action_kinds.base import FollowUpCommand

if TYPE_CHECKING:
    from sentry.notebooks.endpoints.serializers.action_request import (
        NotebookActionRequestFollowUpResponse,
    )


class NotebookProducerRun(abc.ABC):
    """The producer's run for one notebook, read under the apply locks."""

    @abc.abstractmethod
    def queue_follow_up(self, command: FollowUpCommand, actor_id: int | None) -> UUID:
        """Send the producer a command for an action request, and return its request ID."""

    @abc.abstractmethod
    def queue_recheck(self, action_request: NotebookActionRequest, actor_id: int) -> UUID | None:
        """Ask the producer to check the request's report again, and return the command's
        request ID. None if the producer can't do that now.
        """

    @abc.abstractmethod
    def follow_up_failed(self, action_request: NotebookActionRequest) -> bool: ...

    @abc.abstractmethod
    def can_resend_follow_up(self, action_request: NotebookActionRequest) -> bool:
        """Whether the request's failed follow-up never reached the producer and can go again."""

    @abc.abstractmethod
    def resend_follow_up(self, action_request: NotebookActionRequest) -> None: ...


class NotebookProducer(abc.ABC):
    """What a producer that writes notebooks plugs into the notebook API."""

    # Type hints for the API schema of a follow-up's status, reason, and rerun.
    follow_up_status_hint: ClassVar[object] = str
    follow_up_reason_hint: ClassVar[object] = str | None
    follow_up_rerun_hint: ClassVar[object] = str | None
    # What the notebook list accepts for runStatus.
    run_statuses: ClassVar[Sequence[str]] = ()

    @abc.abstractmethod
    def lock_run(
        self, notebook: Notebook, *, lock: bool, workflow_binding_id: int | None
    ) -> NotebookProducerRun:
        """Read the notebook's run, locking it if asked. Callers hold the notebook lock."""

    @abc.abstractmethod
    def follow_ups(
        self, item_list: Sequence[NotebookActionRequest]
    ) -> Mapping[tuple[int, UUID], NotebookActionRequestFollowUpResponse]:
        """What the producer did with each request's follow-up, by notebook and request ID."""


PRODUCERS: dict[str, NotebookProducer] = {}


def register_producer(source_type: str, producer: NotebookProducer) -> None:
    # Re-running ready() with a new instance is fine; a second producer type isn't.
    existing = PRODUCERS.setdefault(source_type, producer)
    if type(existing) is not type(producer):
        raise ValueError(f"{source_type!r} already has a producer: {type(existing).__name__}")


def get_producer(source_type: str) -> NotebookProducer | None:
    return PRODUCERS.get(source_type)


def _by_producer(notebooks: Iterable[Notebook]) -> dict[NotebookProducer, list[Notebook]]:
    # One call per producer, even when it's registered for several source types.
    groups: dict[NotebookProducer, list[Notebook]] = {}
    for notebook in notebooks:
        producer = get_producer(notebook.source_type)
        if producer is not None:
            groups.setdefault(producer, []).append(notebook)
    return groups


def follow_ups(
    item_list: Sequence[NotebookActionRequest], notebooks: Mapping[int, Notebook]
) -> dict[tuple[int, UUID], NotebookActionRequestFollowUpResponse]:
    result: dict[tuple[int, UUID], NotebookActionRequestFollowUpResponse] = {}
    notebook_ids = {item.notebook_id for item in item_list}
    for producer, group in _by_producer(notebooks[nid] for nid in notebook_ids).items():
        ids = {notebook.id for notebook in group}
        result.update(producer.follow_ups([item for item in item_list if item.notebook_id in ids]))
    return result


def known_run_statuses() -> set[str]:
    return {status for producer in PRODUCERS.values() for status in producer.run_statuses}


def _producer_hint(attr: str) -> object:
    hints = list(dict.fromkeys(getattr(producer, attr) for producer in PRODUCERS.values()))
    return Union[tuple(hints)] if hints else getattr(NotebookProducer, attr)


def follow_up_status_hint() -> object:
    return _producer_hint("follow_up_status_hint")


def follow_up_reason_hint() -> object:
    return _producer_hint("follow_up_reason_hint")


def follow_up_rerun_hint() -> object:
    return _producer_hint("follow_up_rerun_hint")
