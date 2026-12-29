from __future__ import annotations

import abc
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from rest_framework.serializers import Serializer

from sentry.pipeline.views.base import ApiPipelineSteps, PipelineView


class PipelineProvider[P](abc.ABC):
    """
    A class implementing the PipelineProvider interface provides the pipeline
    views that the Pipeline will traverse through.
    """

    def __init__(self) -> None:
        self.config: dict[str, Any] = {}

    # abstract
    """
    A unique identifier (e.g. 'slack'). Used to lookup sibling classes and
    the `key` used when creating Integration objects.
    """
    key: str

    @property
    @abc.abstractmethod
    def name(self) -> str:
        """A human readable name (e.g. 'Slack')."""

    @abc.abstractmethod
    def get_pipeline_views(self) -> Sequence[PipelineView[P] | Callable[[], PipelineView[P]]]:
        """
        Returns a list of instantiated views which implement the PipelineView
        interface. Each view will be dispatched in order.
        >>> return [OAuthInitView(), OAuthCallbackView()]
        """

    def get_icon_url(self) -> str | None:
        """
        Return the URL of the provider's logo. UIs use it in place of the logo
        they bundle for `key`. None keeps the bundled logo.
        """
        return None

    def get_pipeline_api_steps(self) -> ApiPipelineSteps[P] | None:
        """
        Return API step objects for this provider's pipeline, or None if API
        mode is not supported. Override to enable the pipeline API.
        """
        return None

    def get_initial_data_serializer_cls(self) -> type[Serializer[Any]] | None:
        """
        Return a DRF serializer class that validates initial data sent
        alongside the pipeline initialize request. Validated fields are bound
        to pipeline state before the first step runs.

        Override to accept provider-specific data at initialization time
        (e.g. installation_id for provider-initiated GitHub installs).
        """
        return None

    def update_config(self, config: Mapping[str, Any]) -> None:
        """
        Use update_config to allow additional provider configuration be assigned to
        the provider instance. This is useful for example when nesting
        pipelines and the provider needs to be configured differently.
        """
        self.config.update(config)

    def set_pipeline(self, pipeline: P) -> None:
        """
        Used by the pipeline to give the provider access to the executing pipeline.
        """
        self.pipeline = pipeline
