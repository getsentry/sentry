# Please do not use
#     from __future__ import annotations
# in modules such as this one where hybrid cloud data models or service classes are
# defined, because we want to reflect on type annotations and avoid forward references.

from enum import StrEnum
from typing import Any

from pydantic import Field

from sentry.hybridcloud.rpc import RpcModel


class RpcRepository(RpcModel):
    id: int
    organization_id: int
    name: str
    external_id: str | None
    config: dict[str, Any] = Field(repr=False)
    integration_id: int | None
    provider: str | None
    status: int
    url: str | None


class RpcCreateRepository(RpcModel):
    name: str
    external_id: str | None
    config: dict[str, Any] = Field(repr=False)
    integration_id: int
    provider: str
    status: int
    url: str


class RpcRepositoryRename(RpcModel):
    id: int
    external_id: str
    # The values the caller read. The rename is skipped if the row changed since.
    expected_name: str
    expected_url: str | None
    expected_config_name: str | None
    name: str
    url: str


class RepointIntegrationOp(StrEnum):
    """Why an organization's data moves from one integration to another. Each operation
    limits which rows it moves, and runs only while enabled in
    `repository.repoint-integration-data.enabled-ops`."""

    # From a Bitbucket workspace's Connect integration to its Forge integration.
    BITBUCKET_CONNECT_TO_FORGE = "bitbucket_connect_to_forge"


class RpcRepointIntegrationResult(RpcModel):
    # Whether the operation was enabled and ran. False when it's unknown or not enabled,
    # and nothing moved, and from a cell too old to report it.
    applied: bool = False
    repositories: int
    code_mappings: int
    external_issues: int
    external_actors: int
    project_options: int
