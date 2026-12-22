from typing import Any

import meteorjson as orjson


def get_old_json_paths(filename: str) -> Any:
    try:
        with open(filename, "rb") as f:
            old_raw_paths = orjson.loads(f.read())["paths"]
    except OSError:
        raise Exception(
            "Generate old OpenAPI files before running this command. Run `make build-api-docs` directly."
        )
    return old_raw_paths


def get_old_json_components(filename: str) -> Any:
    try:
        with open(filename, "rb") as f:
            old_raw_components = orjson.loads(f.read())["components"]
    except OSError:
        raise Exception(
            "Generate old OpenAPI files before running this command. Run `make build-api-docs` directly."
        )
    return old_raw_components


OPENAPI_TAGS = [
    {
        "name": "Investigations",
        "description": "Private endpoints for investigation notebooks and agent workflows. Requires the organizations:investigations feature and open organization membership. Notebook and workflow versions are independent optimistic concurrency tokens.",
        "x-display-description": True,
    },
    {
        "name": "Notebooks",
        "description": "Endpoints for notebooks, which people and Seer agents write. Requires the organizations:investigations feature and open organization membership. A notebook's version is an optimistic concurrency token.",
        "x-display-description": True,
    },
    {
        "name": "Teams",
        "description": "Endpoints for teams",
        "x-display-description": False,
        "externalDocs": {
            "description": "Found an error? Let us know.",
            "url": "https://github.com/getsentry/sentry-docs/issues/new/?title=API%20Documentation%20Error:%20/api/teams/&template=api_error_template.md",
        },
    },
    {
        "name": "Organizations",
        "description": "Endpoints for organizations",
        "x-display-description": False,
        "externalDocs": {
            "description": "Found an error? Let us know.",
            "url": "https://github.com/getsentry/sentry-docs/issues/new/?title=API%20Documentation%20Error:%20/api/organizations/&template=api_error_template.md",
        },
    },
    {
        "name": "Projects",
        "description": "Endpoints for projects",
        "x-display-description": False,
        "externalDocs": {
            "description": "Found an error? Let us know.",
            "url": "https://github.com/getsentry/sentry-docs/issues/new/?title=API%20Documentation%20Error:%20/api/projects/&template=api_error_template.md",
        },
    },
    {
        "name": "Events",
        "x-sidebar-name": "Events & Issues",
        "description": "Endpoints for events and issues",
        "x-display-description": False,
        "externalDocs": {
            "description": "Found an error? Let us know.",
            "url": "https://github.com/getsentry/sentry-docs/issues/new/?title=API%20Documentation%20Error:%20/api/events/&template=api_error_template.md",
        },
    },
    {
        "name": "Releases",
        "description": "Endpoints for releases",
        "x-display-description": False,
        "externalDocs": {
            "description": "Found an error? Let us know.",
            "url": "https://github.com/getsentry/sentry-docs/issues/new/?title=API%20Documentation%20Error:%20/api/releases/&template=api_error_template.md",
        },
    },
    {
        "name": "Integration",
        "x-sidebar-name": "Integration Platform",
        "description": "Endpoints for the integration platform",
        "x-display-description": False,
        "externalDocs": {
            "description": "Found an error? Let us know.",
            "url": "https://github.com/getsentry/sentry-docs/issues/new/?title=API%20Documentation%20Error:%20/api/integration-platform/&template=api_error_template.md",
        },
    },
    {
        "name": "SCIM",
        "x-sidebar-name": "SCIM",
        "description": "System for Cross-Domain Identity Management ([SCIM](http://www.simplecloud.info/)) is a standard implemented by Identity Providers and applications in order to facilitate federated identity management. Through these APIs you can add and delete members as well as teams, and look up which SCIM features, resource types, and schemas Sentry supports. Sentry SaaS customers must be on a Business Plan with SAML2 Enabled. SCIM uses a bearer token for authentication that is created when SCIM is enabled. For how to enable SCIM, see our docs [here](/organization/authentication/sso/#scim-provisioning).\n Sentry's SCIM API does not currently support syncing passwords, or setting any User attributes other than `active`.",
        "x-display-description": True,
        "externalDocs": {
            "description": "Found an error? Let us know.",
            "url": "https://github.com/getsentry/sentry-docs/issues/new/?title=API%20Documentation%20Error:%20/api/integration-platform/&template=api_error_template.md",
        },
    },
    {
        # Not using visibility here since users won't be aware what that is, this "name" is only used in the URL so not
        # a big deal that its missing Performance
        "name": "Discover",
        "x-sidebar-name": "Discover & Performance",
        "description": "Discover and Performance allow you to slice and dice your Error and Transaction events",
        "x-display-description": True,
        "externalDocs": {
            "description": "Found an error? Let us know.",
            "url": "https://github.com/getsentry/sentry-docs/issues/new/?title=API%20Documentation%20Error:%20/api/integration-platform/&template=api_error_template.md",
        },
    },
    {
        "name": "Explore",
        "x-sidebar-name": "Explore",
        "description": "Explore allow you to slice and dice your events",
        "x-display-description": True,
        "externalDocs": {
            "description": "Found an error? Let us know.",
            "url": "https://github.com/getsentry/sentry-docs/issues/new/?title=API%20Documentation%20Error:%20/api/integration-platform/&template=api_error_template.md",
        },
    },
    {
        "name": "Dashboards",
        "x-sidebar-name": "Dashboards",
        "description": "Endpoints for Dashboards",
        "x-display-description": False,
        "externalDocs": {
            "description": "Found an error? Let us know.",
            "url": "https://github.com/getsentry/sentry-docs/issues/new/?title=API%20Documentation%20Error:%20/api/integration-platform/&template=api_error_template.md",
        },
    },
    {
        "name": "Crons",
        "x-sidebar-name": "Crons",
        "description": "Endpoints for Crons",
        "x-display-description": False,
        "externalDocs": {
            "description": "Found an error? Let us know.",
            "url": "https://github.com/getsentry/sentry-docs/issues/new/?title=API%20Documentation%20Error:%20/api/integration-platform/&template=api_error_template.md",
        },
    },
    {
        "name": "Replays",
        "x-sidebar-name": "Replays",
        "description": "Endpoints for Replays",
        "x-display-description": False,
        "externalDocs": {
            "description": "Found an error? Let us know.",
            "url": "https://github.com/getsentry/sentry-docs/issues/new/?title=API%20Documentation%20Error:%20/api/integration-platform/&template=api_error_template.md",
        },
    },
    {
        "name": "Spike Protection",
        "x-sidebar-name": "Spike Protection Notifications",
        "description": "Endpoints for Spike Protection Notifications",
        "x-display-description": False,
        "externalDocs": {
            "description": "Found an error? Let us know.",
            "url": "https://github.com/getsentry/sentry-docs/issues/new/?title=API%20Documentation%20Error:%20/api/integration-platform/&template=api_error_template.md",
        },
    },
    {
        "name": "Monitors",
        "x-sidebar-name": "Monitors & Alerts",
        "description": "Endpoints for Monitors and Alerts",
        "x-display-description": False,
        "externalDocs": {
            "description": "Found an error? Let us know.",
            "url": "https://github.com/getsentry/sentry-docs/issues/new/?title=API%20Documentation%20Error:%20/monitors/&template=api_error_template.md",
        },
    },
    {
        "name": "Integrations",
        "x-sidebar-name": "Integrations",
        "description": "Endpoints for Integrations",
        "x-display-description": False,
        "externalDocs": {
            "description": "Found an error? Let us know.",
            "url": "https://github.com/getsentry/sentry-docs/issues/new/?title=API%20Documentation%20Error:%20/api/integration-platform/&template=api_error_template.md",
        },
    },
    {
        "name": "Environments",
        "x-sidebar-name": "Environments",
        "description": "Endpoints for Environments",
        "x-display-description": False,
        "externalDocs": {
            "description": "Found an error? Let us know.",
            "url": "https://github.com/getsentry/sentry-docs/issues/new/?title=API%20Documentation%20Error:%20/api/integration-platform/&template=api_error_template.md",
        },
    },
    {
        "name": "Users",
        "x-sidebar-name": "Users",
        "description": "Endpoints for Users",
        "x-display-description": False,
        "externalDocs": {
            "description": "Found an error? Let us know.",
            "url": "https://github.com/getsentry/sentry-docs/issues/new/?title=API%20Documentation%20Error:%20/api/integration-platform/&template=api_error_template.md",
        },
    },
    {
        "name": "Seer",
        "description": "Endpoints for Seer features",
        "x-display-description": False,
        "externalDocs": {
            "description": "Found an error? Let us know.",
            "url": "https://github.com/getsentry/sentry-docs/issues/new/?title=API%20Documentation%20Error:%20/api/seer/&template=api_error_template.md",
        },
    },
    {
        "name": "Mobile Builds",
        "description": "Endpoints for mobile build analysis",
        "x-display-description": False,
        "externalDocs": {
            "description": "Found an error? Let us know.",
            "url": "https://github.com/getsentry/sentry-docs/issues/new/?title=API%20Documentation%20Error:%20/api/organizations/preprodartifacts/size-analysis/&template=api_error_template.md",
        },
    },
    {
        "name": "Snapshots",
        "description": "Endpoints for snapshot testing",
        "x-display-description": False,
        "externalDocs": {
            "description": "Found an error? Let us know.",
            "url": "https://github.com/getsentry/sentry-docs/issues/new/?title=API%20Documentation%20Error:%20/api/snapshots/&template=api_error_template.md",
        },
    },
    {
        "name": "Profiling",
        "description": "Endpoints for retrieving profiling data, flamegraphs, and profile chunks",
        "x-display-description": False,
        "externalDocs": {
            "description": "Found an error? Let us know.",
            "url": "https://github.com/getsentry/sentry-docs/issues/new/?title=API%20Documentation%20Error:%20/api/profiling/&template=api_error_template.md",
        },
    },
    {
        "name": "Flags",
        "description": "Endpoints for retrieving feature flag change logs",
        "x-display-description": False,
        "externalDocs": {
            "description": "Found an error? Let us know.",
            "url": "https://github.com/getsentry/sentry-docs/issues/new/?title=API%20Documentation%20Error:%20/api/flags/&template=api_error_template.md",
        },
    },
    {
        "name": "Timeseries Annotations",
        "description": "Endpoints for timeseries annotations. An annotation marks a point in time when an external event could change the shape of the data.",
        "x-display-description": False,
        "externalDocs": {
            "description": "Found an error? Let us know.",
            "url": "https://github.com/getsentry/sentry-docs/issues/new/?title=API%20Documentation%20Error:%20/api/organizations/timeseries-annotations/&template=api_error_template.md",
        },
    },
    {
        "name": "Secret Scanning",
        "description": "Endpoints for reporting exposed Sentry tokens so they can be revoked.",
        "x-display-description": False,
    },
]
