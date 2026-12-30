# Operation routing metadata

The public OpenAPI output includes `x-sentry-routing` on each operation:

```json
{"x-sentry-routing": {"silo": "cell", "organizationParameter": "organization_id_or_slug"}}
```

`silo` describes the endpoint class's declared availability:

| Value     | Meaning                                                                      |
| --------- | ---------------------------------------------------------------------------- |
| `control` | Declared for control silo.                                                   |
| `cell`    | Declared for cell silo.                                                      |
| `both`    | Declared for control and cell; callers must preserve their intended context. |
| `unknown` | No matching declaration that identifies control/cell availability.           |

This is not a preferred destination, a gateway-support guarantee, or a promise
that every handler behaves identically in those contexts. For example,
`GET /organizations/` has `both` availability, but control returns an authorized
global catalog and a cell returns its local catalog. Handlers can impose further
method-specific restrictions. Monolith deployments retain their existing behavior.

`organizationParameter`, when present, names the generated path parameter that
identifies the organization. It must also occur in the canonical path. The names
come from the organization kwargs understood by the backend gateway, rather than
prefixes such as `/organizations/`, `/projects/`, or `/teams/`. A control operation
can have an organization parameter. Missing or ambiguous parameter metadata does
not invent one.

The hooks collect declarations by path and HTTP method, including existing legacy
operations whose paths can be matched reliably. Unmatched operations stay
`unknown`. Collection resets on every schema build, including the omission guard's
baseline build. Issue aliases retain metadata through canonicalization, and the
extension is preserved when the schema is dereferenced. Publication rules, request
and response schemas, and runtime routing are unchanged.

SDK generators can embed these facts without an additional metadata request.
An organization's public locality URL remains runtime information supplied by
bootstrap, configuration, organization listings (`links.regionUrl`), or optional
discovery. This extension contains no deployment URLs, credentials, private cell
addresses, cache policy, or automatic host selection.

# Idempotent operations

Every endpoint that publishes a `POST`, `PUT`, `PATCH`, or `DELETE` must declare
`idempotent_methods`, and the build fails if it doesn't. An operation carries
`"x-sentry-idempotent": true` when its endpoint lists the method there:

```python
class DifAssembleEndpoint(ProjectEndpoint):
    publish_status = {"POST": ApiPublishStatus.PRIVATE}
    idempotent_methods = frozenset({"POST"})
```

It means a client may resend the identical request after a timeout or a 5xx
response without changing the outcome, so generated clients can retry it like a
`GET`. Only list methods that are not already safe (RFC 9110 §9.2.1): the build
fails for `GET`, `HEAD`, `OPTIONS`, `TRACE`, or a method the endpoint does not
declare in `publish_status`. Use `idempotent_methods = frozenset()` when none of
the endpoint's writes are safe to resend. A missing marker means "not known to be
idempotent", including `PUT` and `DELETE`, whose handlers do not all live up to
RFC 9110 §9.2.2.

List a method only when resending the identical request after the first one
succeeded leaves the same state, writes no new rows, audit log entries, or
Activity, sends no email or webhook, queues no task that doesn't converge, and
does not return an error. A `DELETE` that answers a resend with 404 does not
qualify yet.

Like routing, declarations are collected for every endpoint and reset on every
build. The marker appears only on operations that are in the generated schema.

# Project scope

`x-sentry-project-scope` says how an operation's request names the projects
whose data it returns or changes. Clients that limit a caller to some projects,
such as the Sentry CLI and MCP server, read it instead of keeping their own list
of endpoints. It is a string:

| Value                | Meaning                                                                                                                                                                    |
| -------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `path`               | The path names the project.                                                                                                                                                |
| `filter`             | An organization endpoint that takes the `project` query parameter (numeric project IDs) and returns or changes only those projects' data.                                  |
| `org-metadata`       | A read-only organization endpoint whose response holds no project's issues, events, replays, or other telemetry, such as settings, members, integrations, and saved views. |
| `response:<pointer>` | A `GET` that looks something up by ID alone. The numeric ID of the project it belongs to is at `<pointer>` in the response body, such as `response:/project/id`.           |

`<pointer>` is an RFC 6901 JSON pointer, plus a `*` segment that matches every
element of an array: `response:/projects/*/id`. The value at the pointer can be
a numeric string and, for objects that belong to no project, `null`.

Most operations get their value from the schema, so endpoints don't declare it:

- `path` on every operation whose path contains `{project_id_or_slug}`.
- `filter` on every other operation that documents the `project` query
  parameter, such as with `OrganizationParams.PROJECT` in `@extend_schema`.
  Document it only when the handler limits its results to those projects, which
  `get_projects`, `get_filter_params`, and `get_snuba_params` do.

An organization-level endpoint declares the rest per method, and a declaration
wins over a derived `filter`:

```python
class OrganizationReleaseDetailsEndpoint(OrganizationReleasesBaseEndpoint):
    publish_status = {
        "DELETE": ApiPublishStatus.PUBLIC,
        "GET": ApiPublishStatus.PUBLIC,
        "PUT": ApiPublishStatus.PUBLIC,
    }
    project_scope = {"GET": "response:/projects/*/id"}
```

The build fails for any other value, for `org-metadata` or `response:` on a
method other than `GET`, for a method the endpoint does not declare in
`publish_status`, for a declaration on a path that contains
`{project_id_or_slug}`, and for a `response:` pointer that does not reach a
string or integer field in the operation's 200 response schema. A method
without a value is not known to respect a project limit. Subclasses inherit the
declaration, like `idempotent_methods`; set `project_scope = {}` on a subclass
whose handler it doesn't hold for. Declarations are collected for every
endpoint and reset on every build.

# Response fields

Every field in a public operation's success (2xx) response needs a description
and a type. Both reach the API docs and the clients generated from the schema,
such as `@sentry/api`.

Describe a TypedDict field by wrapping its type in `Annotated`; type checkers
see only the inner type:

```python
from typing import Annotated

from sentry.apidocs.descriptions import ApiDescription


class TeamResponse(TypedDict):
    id: Annotated[str, ApiDescription("The team ID")]
    isMember: Annotated[bool, ApiDescription("Whether the requesting user is a member of the team")]
```

Describe a serializer field with `help_text`. Write for any API client: say
"the requesting user" rather than "you", and don't refer to pages in Sentry's UI.

A field is untyped when its schema is `Any` (`{}`), `dict[str, Any]`, an object
without properties, or a list of those. Replace it with a TypedDict or a
concrete type that matches what the endpoint returns. A TypedDict without any
fields gets `maxProperties: 0`, so it counts as typed: use one for a response
that is always `{}`.

A few fields hold data whose shape Sentry doesn't define, such as the contexts
an SDK sent. Type those as `JsonValue` from `sentry.apidocs.formats`: the schema
lists every JSON type, and the check counts it as typed. Don't use it for a
field you can type.

When another schema already pins a field down, such as a JSON Schema the code
validates the data against, build the field's schema from it with
`Annotated[T, ApiSchema(build)]` instead of copying it into a TypedDict, so the
two can't drift. `sentry.apidocs.json_schemas` converts a JSON Schema, including
one from sentry-kafka-schemas, and fails when a property has no description.

`tests/apidocs/test_response_coverage.py` checks this after `make build-api-docs`.
Fields that already lacked a description or a type are listed in
`tests/apidocs/response-coverage-baseline.txt`, so the check fails only for new
ones. Each entry names a TypedDict field by its declaring class, for example
`missing-description sentry.api.serializers.models.team.BaseTeamSerializerResponse.slug`,
and any other field by its path from the operation or component. Reusing a
TypedDict in another endpoint adds no entries.

When you fix a listed field, the check fails until you remove its entry. Remove
entries with:

```shell
make build-api-docs
python -m sentry.apidocs.response_coverage --prune
```

Don't add entries to the baseline; describe and type new fields instead.

# Internal spec

`make build-internal-api-docs` builds a spec that is never published, in
`.artifacts/internal-api-docs/openapi.json`. It has every public operation, and
every unpublished (`PRIVATE` or `EXPERIMENTAL`) endpoint method that declares a
schema with `@extend_schema`, on the method or on its class. Each operation has
its publish status in `x-sentry-publish-status`. The checks that keep the
published reference complete, such as tags and descriptions, skip unpublished
operations. An unpublished operation that doesn't describe a successful response,
such as a method drf-spectacular couldn't read, is left out.

Two things read it:

- The frontend's API types. `make build-internal-api-contracts` writes the
  operations that the app's `@sentry/api` version doesn't have to
  `static/app/utils/api/internalApiRoutes.generated.ts`, so `apiOptions.query()` can
  infer their responses. CI fails when that file is out of date. When you change
  the response of an unpublished endpoint that declares a schema, run the target
  and commit the file.
- The test response check (`SENTRY_OPENAPI_RESPONSE_CHECK`), which checks test
  responses against every operation in it. For an unpublished operation it only
  checks successful responses, since those are what the frontend's types describe.
