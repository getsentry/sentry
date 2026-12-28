"""Attributes of the sessions v2 item: one EAP row per session update.

A session is a short series of rows that share `sentry.session_id`; the row with the highest
`session.sequence` (or the newest timestamp) is its current state. Relay writes the attributes
below. Anything a user sets with `setSessionAttribute()` resolves like any other tag.
"""

from typing import Literal

from sentry.search.eap import constants
from sentry.search.eap.columns import ResolvedAttribute
from sentry.search.eap.common_columns import COMMON_COLUMNS
from sentry.search.eap.sessions.agent import AGENT_ATTRIBUTE_DEFINITIONS

# Statuses that make a session unhealthy. Errored includes unhandled includes crashed; abnormal
# (ANR, killed by the OS) is unhealthy on its own. A session with errors > 0 is unhealthy too.
UNHEALTHY_SESSION_STATUSES = ("errored", "crashed", "abnormal", "unhandled")

SESSION_ID_ALIAS = "session.id"
SESSION_ID_INTERNAL = "sentry.session_id"

SESSIONS_ATTRIBUTE_DEFINITIONS = {
    column.public_alias: column
    for column in COMMON_COLUMNS
    + [
        ResolvedAttribute(
            public_alias=SESSION_ID_ALIAS,
            internal_name=SESSION_ID_INTERNAL,
            search_type="string",
        ),
        ResolvedAttribute(
            public_alias="trace",
            internal_name="sentry.trace_id",
            search_type="string",
        ),
        ResolvedAttribute(
            public_alias="id",
            internal_name="sentry.item_id",
            search_type="string",
        ),
        # The row's timestamp as a number of seconds, for min() and max().
        ResolvedAttribute(
            public_alias="session.timestamp",
            internal_name="sentry.timestamp",
            internal_type=constants.DOUBLE,
            search_type="number",
        ),
        ResolvedAttribute(
            public_alias="session.status",
            internal_name="session.status",
            search_type="string",
        ),
        ResolvedAttribute(
            public_alias="session.errors",
            internal_name="session.errors",
            search_type="integer",
        ),
        ResolvedAttribute(
            public_alias="session.sequence",
            internal_name="session.sequence",
            search_type="integer",
        ),
        ResolvedAttribute(
            public_alias="session.duration",
            internal_name="session.duration",
            search_type="second",
        ),
        ResolvedAttribute(
            public_alias="session.started",
            internal_name="session.started",
            internal_type=constants.DOUBLE,
            search_type="number",
        ),
        ResolvedAttribute(
            public_alias="session.init",
            internal_name="session.init",
            search_type="boolean",
        ),
        ResolvedAttribute(
            public_alias="sdk.name",
            internal_name="sentry.sdk.name",
            search_type="string",
            secondary_alias=True,
        ),
        ResolvedAttribute(
            public_alias="sdk.version",
            internal_name="sentry.sdk.version",
            search_type="string",
            secondary_alias=True,
        ),
        ResolvedAttribute(
            public_alias="sentry.sdk.name",
            internal_name="sentry.sdk.name",
            search_type="string",
        ),
        ResolvedAttribute(
            public_alias="sentry.sdk.version",
            internal_name="sentry.sdk.version",
            search_type="string",
        ),
        # An agent session's summary of its spans (agent.py).
        *AGENT_ATTRIBUTE_DEFINITIONS,
    ]
}

SESSIONS_INTERNAL_TO_PUBLIC_ALIAS_MAPPINGS: dict[
    Literal["string", "number", "boolean"], dict[str, str]
] = {
    "string": {
        definition.internal_name: definition.public_alias
        for definition in SESSIONS_ATTRIBUTE_DEFINITIONS.values()
        if not definition.secondary_alias and definition.search_type == "string"
    },
    "boolean": {
        definition.internal_name: definition.public_alias
        for definition in SESSIONS_ATTRIBUTE_DEFINITIONS.values()
        if not definition.secondary_alias and definition.search_type == "boolean"
    },
    "number": {
        definition.internal_name: definition.public_alias
        for definition in SESSIONS_ATTRIBUTE_DEFINITIONS.values()
        if not definition.secondary_alias and definition.search_type not in ("string", "boolean")
    },
}
