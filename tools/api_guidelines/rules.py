from dataclasses import dataclass
from enum import StrEnum, unique


# a duplicate code would otherwise become a silent alias of the first rule
@unique
class ApiRule(StrEnum):
    """
    Rule codes tracked by the API guidelines tooling, from every source in RuleSource

    The flake rules are defined, with their messages, in tools/flake8_plugin.py. S021-S023
    and S034 are listed for reference: they're always enforced and have no baseline. S025-S028
    and S036-S037 are baselined. S036-S037 come from the OpenAPI response check, whose reports
    tools/api_guidelines/openapi_response.py reads. S039-S040 come from diffing the public spec in
    tools/api_guidelines/schema_diff.py. Later stages add their codes here
    """

    S021 = "S021"
    S022 = "S022"
    S023 = "S023"
    S025 = "S025"
    S026 = "S026"
    S027 = "S027"
    S028 = "S028"
    S034 = "S034"
    S036 = "S036"
    S037 = "S037"
    S039 = "S039"
    S040 = "S040"


class RuleSource(StrEnum):
    """Where a rule's findings come from"""

    # tools/flake8_plugin.py
    FLAKE8 = "flake8"
    # the test responses src/sentry/testutils/pytest/openapi_responses.py checks against the schema
    OPENAPI_RESPONSE = "openapi_response"
    # tools/api_guidelines/schema_diff.py, diffing the public spec at the merge base and the head
    SCHEMA_DIFF = "schema_diff"


@dataclass(frozen=True)
class RuleConfig:
    """
    `summary` one line shared by the report card legend, the Slack post and PR warnings so they say
    the same thing. The full messages are in the rule's source
    `source` where the rule's findings come from
    `baselined` whether existing findings are kept in exceptions.json as legacy debt. S021-S023 and
    S034 are always enforced and have no baseline. Neither do S039-S040, which only see the PR's
    own removals
    `title` a plain-words heading for the PR comment, set for every rule the comment shows
    `fix` one line on how to fix it, shown under `title`
    `docs_url` a link to the docs on how to fix it, shown after `fix`
    """

    summary: str
    source: RuleSource
    baselined: bool = False
    title: str = ""
    fix: str = ""
    docs_url: str = ""


# how to declare inputs in @extend_schema, which is the fix for every input rule
METHOD_DECORATOR_DOCS = "https://develop.sentry.dev/backend/api/public/#5-method-decorator"
# no docs on deprecating a single field yet, so this links the endpoint deprecation policy
DEPRECATION_DOCS = "https://develop.sentry.dev/backend/api/deprecation-policy/"

RULES: dict[ApiRule, RuleConfig] = {
    ApiRule.S021: RuleConfig(
        "a response type in @extend_schema is missing from the Response[T] annotation",
        source=RuleSource.FLAKE8,
    ),
    ApiRule.S022: RuleConfig(
        "a published method's response type is missing or a bare Response",
        source=RuleSource.FLAKE8,
    ),
    ApiRule.S023: RuleConfig(
        "a field left out of the public schema has no reason", source=RuleSource.FLAKE8
    ),
    ApiRule.S025: RuleConfig(
        "validated input isn't declared in @extend_schema",
        source=RuleSource.FLAKE8,
        baselined=True,
        title="Validated input that isn't in the schema",
        fix="Add the serializer to `@extend_schema(parameters=...)` or `request=`.",
        docs_url=METHOD_DECORATOR_DOCS,
    ),
    ApiRule.S026: RuleConfig(
        "query or body param read without a declared serializer",
        source=RuleSource.FLAKE8,
        baselined=True,
        title="Params read straight off the request",
        fix="Read them through a serializer declared in `@extend_schema` (`parameters=` for query params, `request=` for the body). An `OpenApiParameter` only documents a param but doesn't validate it.",
        docs_url=METHOD_DECORATOR_DOCS,
    ),
    ApiRule.S027: RuleConfig(
        "query or body param read with a computed key",
        source=RuleSource.FLAKE8,
        baselined=True,
        title="Params read with a computed key",
        fix="Read them through a serializer declared in `@extend_schema`, since no schema can document a computed key.",
        docs_url=METHOD_DECORATOR_DOCS,
    ),
    ApiRule.S028: RuleConfig(
        "the whole query string or body is passed into a call",
        source=RuleSource.FLAKE8,
        baselined=True,
        title="The whole query string or body passed into a call",
        fix="Validate it with a serializer declared in `@extend_schema` before passing it on.",
        docs_url=METHOD_DECORATOR_DOCS,
    ),
    ApiRule.S034: RuleConfig(
        "a returned status code isn't declared in @extend_schema responses",
        source=RuleSource.FLAKE8,
    ),
    ApiRule.S036: RuleConfig(
        "a test got a status code the schema's responses don't document",
        source=RuleSource.OPENAPI_RESPONSE,
        baselined=True,
        title="Response status that isn't in the schema",
        fix="Add the status to `responses` in `@extend_schema`.",
        docs_url=METHOD_DECORATOR_DOCS,
    ),
    ApiRule.S037: RuleConfig(
        "a test got a response body that doesn't match the schema",
        source=RuleSource.OPENAPI_RESPONSE,
        baselined=True,
        title="Response body that doesn't match the schema",
        fix="Fix the response serializer in `@extend_schema`, or the endpoint.",
        docs_url=METHOD_DECORATOR_DOCS,
    ),
    ApiRule.S039: RuleConfig(
        "a response field is removed without being deprecated first",
        source=RuleSource.SCHEMA_DIFF,
        title="Response field removed without a deprecation",
        fix="Put the field back and mark it with `deprecate=` in `@sentry_schema_serializer` on its response TypedDict. Set a `date` to schedule its brownouts, and remove it after they're done.",
        docs_url=DEPRECATION_DOCS,
    ),
    ApiRule.S040: RuleConfig(
        "a response shape is removed from a union without being deprecated first",
        source=RuleSource.SCHEMA_DIFF,
        title="Response shape removed without a deprecation",
        fix="If a request change removed this response shape, deprecate that request field first. Otherwise put the shape back and deprecate its fields.",
        docs_url=DEPRECATION_DOCS,
    ),
}

BASELINED_RULES = frozenset(rule for rule, config in RULES.items() if config.baselined)
# baselined rules the flake8 scan finds. generate_baseline leaves the rest alone
FLAKE8_BASELINED_RULES = frozenset(
    rule for rule in BASELINED_RULES if RULES[rule].source == RuleSource.FLAKE8
)
# the rules the OpenAPI response check reports, read by tools/api_guidelines/openapi_response.py
OPENAPI_RESPONSE_RULES = frozenset(
    rule for rule, config in RULES.items() if config.source == RuleSource.OPENAPI_RESPONSE
)
