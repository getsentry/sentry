from collections.abc import Sequence
from typing import overload

from django.contrib.postgres.fields.array import ArrayField
from django.db import models

from sentry.conf.server import SENTRY_SCOPE_HIERARCHY_MAPPING, SENTRY_SCOPES


def add_scope_hierarchy(curr_scopes: Sequence[str]) -> list[str]:
    """
    Adds missing hierarchy scopes to the list of scopes. Returns an
    alphabetically sorted list of final scopes.
    """
    new_scopes = set(curr_scopes)
    for scope in curr_scopes:
        if scope in SENTRY_SCOPES:
            new_scopes = new_scopes.union(SENTRY_SCOPE_HIERARCHY_MAPPING[scope])
    return sorted(new_scopes)


class ApiScopes(Sequence[str]):
    project = (
        ("project:read"),
        ("project:write"),
        ("project:admin"),
        ("project:releases"),
        ("project:distribution"),
    )

    team = (("team:read"), ("team:write"), ("team:admin"))

    event = (("event:read"), ("event:write"), ("event:admin"))

    org = (("org:read"), ("org:write"), ("org:integrations"), ("org:admin"), ("org:ci"))

    member = (("member:read"), ("member:write"), ("member:admin"), ("member:invite"))

    alerts = (("alerts:read"), ("alerts:write"))

    artifact = (("artifact:read"), ("artifact:write"), ("artifact:admin"))

    attachment = (("attachment:read"), ("attachment:write"))

    dashboard = (("dashboard:read"), ("dashboard:write"))

    integration = (("integration:read"), ("integration:write"), ("integration:admin"))

    member_directory = ("member_directory:read",)

    membership = (
        ("membership:read"),
        ("membership:write"),
        ("membership:admin"),
        ("membership:invite"),
    )

    organization_meta = ("organization_meta:read",)
    project_meta = ("project_meta:read",)

    release = (("release:read"), ("release:write"))

    replay = (("replay:read"), ("replay:write"))

    saved_query = (("saved_query:read"), ("saved_query:write"))

    seer = (("seer:read"), ("seer:write"))

    sentry_app = (
        ("sentry_app:read"),
        ("sentry_app:write"),
        ("sentry_app:admin"),
        ("sentry_app:publish"),
    )

    telemetry = ("telemetry:read",)

    user_preference = (("user_preference:read"), ("user_preference:write"))

    def __init__(self) -> None:
        self.scopes = (
            self.__class__.project
            + self.__class__.team
            + self.__class__.event
            + self.__class__.org
            + self.__class__.member
            + self.__class__.alerts
            + self.__class__.artifact
            + self.__class__.attachment
            + self.__class__.dashboard
            + self.__class__.integration
            + self.__class__.member_directory
            + self.__class__.membership
            + self.__class__.organization_meta
            + self.__class__.project_meta
            + self.__class__.release
            + self.__class__.replay
            + self.__class__.saved_query
            + self.__class__.seer
            + self.__class__.sentry_app
            + self.__class__.telemetry
            + self.__class__.user_preference
        )

    @overload
    def __getitem__(self, value: int) -> str: ...

    @overload
    def __getitem__(self, value: slice) -> Sequence[str]: ...

    def __getitem__(self, value: int | slice) -> str | Sequence[str]:
        return self.scopes.__getitem__(value)

    def __len__(self) -> int:
        return len(self.scopes)

    def __repr__(self) -> str:
        return self.scopes.__repr__()


class HasApiScopes(models.Model):
    """
    Mixin for models that hold a list of OAuth Scopes.
    """

    class Meta:
        abstract = True

    # Human readable list of scopes
    scope_list = ArrayField(models.TextField(), default=list)

    def get_scopes(self) -> list[str]:
        """
        Returns a list of the token's scopes in alphabetical order.
        """
        return sorted(self.scope_list)

    def has_scope(self, scope: str) -> bool:
        """
        Checks whether the token has the given scope
        """
        return scope in self.get_scopes()
