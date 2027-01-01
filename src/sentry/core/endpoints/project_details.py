import logging
from datetime import timedelta
from typing import Any, NotRequired
from uuid import uuid4

import meteorjson as orjson
from django.db import IntegrityError, router, transaction
from django.db.models import Exists, OuterRef, Q
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.serializers import ListField

from sentry import audit_log, features, roles
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.project import ProjectEndpoint, ProjectPermission
from sentry.api.decorators import require_sudo
from sentry.api.fields.empty_integer import EmptyIntegerField
from sentry.api.fields.sentry_slug import SentrySerializerSlugField
from sentry.api.permissions import StaffPermissionMixin
from sentry.api.serializers import serialize
from sentry.api.serializers.models.project import DetailedProjectResponse, DetailedProjectSerializer
from sentry.api.serializers.rest_framework.list import EmptyListField
from sentry.api.serializers.rest_framework.origin import OriginField
from sentry.apidocs.constants import (
    RESPONSE_BAD_REQUEST,
    RESPONSE_CONFLICT,
    RESPONSE_FORBIDDEN,
    RESPONSE_NO_CONTENT,
    RESPONSE_NOT_FOUND,
)
from sentry.apidocs.examples.project_examples import ProjectExamples
from sentry.apidocs.omissions import sentry_schema_serializer
from sentry.apidocs.parameters import GlobalParams
from sentry.apidocs.response_types import (
    DetailResponse,
    ValidationErrorResponse,
    as_validation_errors,
)
from sentry.auth.principal import acting_user_id
from sentry.constants import (
    PROJECT_SLUG_MAX_LENGTH,
    RESERVED_PROJECT_SLUGS,
    ObjectStatus,
)
from sentry.deletions.models.scheduleddeletion import CellScheduledDeletion
from sentry.dynamic_sampling import get_supported_biases_ids, get_user_biases
from sentry.dynamic_sampling.utils import has_dynamic_sampling
from sentry.grouping.enhancer import EnhancementsConfig
from sentry.grouping.enhancer.exceptions import InvalidEnhancerConfig
from sentry.grouping.fingerprinting import FingerprintingConfig
from sentry.grouping.fingerprinting.exceptions import InvalidFingerprintingConfig
from sentry.ingest.inbound_filters import FilterTypes
from sentry.ingest.legacy_filter_lists import clean_lines, set_list
from sentry.integrations.slack.default_channel import (
    SLACK_DEFAULT_CHANNEL_FEATURE,
    SLACK_DEFAULT_CHANNEL_OPTION,
    SlackDefaultChannel,
    SlackDefaultChannelSerializer,
    build_default_channel,
)
from sentry.issues.highlights import HighlightContextField
from sentry.lang.native.sources import (
    InvalidSourcesError,
    parse_backfill_sources,
    parse_sources,
    redact_source_secrets,
)
from sentry.lang.native.utils import STORE_CRASH_REPORTS_MAX, convert_crashreport_count
from sentry.models.activity import Activity
from sentry.models.group import Group, GroupStatus
from sentry.models.project import Project
from sentry.models.projectbookmark import ProjectBookmark
from sentry.models.projectredirect import ProjectRedirect
from sentry.notifications.utils import has_alert_integration
from sentry.relay.datascrubbing import validate_pii_config_update, validate_pii_selectors
from sentry.seer.autofix.constants import AutofixAutomationTuningSettings
from sentry.seer.similarity.utils import project_uses_seer_similarity
from sentry.tasks.seer.delete_seer_grouping_records import call_seer_delete_project_grouping_records
from sentry.tempest.utils import has_tempest_access

logger = logging.getLogger(__name__)


#: Maximum total number of characters in sensitiveFields.
#: Relay compiles this list into a regex which cannot exceed a certain size.
#: Limit determined experimentally here: https://github.com/getsentry/relay/blob/3105d8544daca3a102c74cefcd77db980306de71/relay-general/src/pii/convert.rs#L289
MAX_SENSITIVE_FIELD_CHARS = 4000


def coerce_to_string_or_none(value: object) -> str | None:
    return None if value is None else str(value)


def clean_newline_inputs(value: str, case_insensitive: bool = True) -> list[str]:
    result = []
    for v in value.split("\n"):
        if case_insensitive:
            v = v.lower()
        v = v.strip()
        if v:
            result.append(v)
    return result


class DynamicSamplingBiasSerializer(serializers.Serializer):
    id = serializers.ChoiceField(required=True, choices=get_supported_biases_ids())
    active = serializers.BooleanField(default=False)

    def validate(self, data: dict[str, object]) -> dict[str, object]:
        if data.keys() != {"id", "active"}:
            raise serializers.ValidationError(
                "Error: Only 'id' and 'active' fields are allowed for bias."
            )
        return data


class ProjectMemberSerializer(serializers.Serializer):
    isBookmarked = serializers.BooleanField(
        help_text="Enables starring the project within the projects tab. Can be updated with **`project:read`** permission.",
        required=False,
    )
    autofixAutomationTuning = serializers.ChoiceField(
        choices=[item.value for item in AutofixAutomationTuningSettings],
        required=False,
        help_text="How aggressively Seer runs Autofix on new issues. Can be updated with **`project:read`** permission.",
    )
    seerScannerAutomation = serializers.BooleanField(
        required=False,
        help_text="Let Seer scan new issues automatically. Can be updated with **`project:read`** permission.",
    )
    seerNightshiftTweaks = serializers.JSONField(required=False, allow_null=True)
    preprodSizeStatusChecksEnabled = serializers.BooleanField(
        help_text="Enable preprod size status checks. Can be updated with **`project:read`** permission.",
        required=False,
    )
    preprodSizeStatusChecksRules = serializers.JSONField(
        required=False,
        help_text="Rules controlling when preprod size status checks fail. Can be updated with **`project:read`** permission.",
    )
    preprodSizePrCommentsEnabled = serializers.BooleanField(
        help_text="Enable preprod size PR comments. Can be updated with **`project:read`** permission.",
        required=False,
    )
    preprodSizePrCommentsRules = serializers.JSONField(
        required=False,
        help_text="Rules controlling which preprod size changes are posted as PR comments. Can be updated with **`project:read`** permission.",
    )
    preprodSnapshotStatusChecksEnabled = serializers.BooleanField(
        required=False,
        help_text="Enable preprod snapshot status checks.",
    )
    preprodSnapshotStatusChecksFailOnAdded = serializers.BooleanField(
        required=False,
        help_text="Fail the preprod snapshot status check when snapshots are added.",
    )
    preprodSnapshotStatusChecksFailOnRemoved = serializers.BooleanField(
        required=False,
        help_text="Fail the preprod snapshot status check when snapshots are removed.",
    )
    preprodSnapshotStatusChecksFailOnChanged = serializers.BooleanField(
        required=False,
        help_text="Fail the preprod snapshot status check when snapshots change.",
    )
    preprodSnapshotStatusChecksFailOnRenamed = serializers.BooleanField(
        required=False,
        help_text="Fail the preprod snapshot status check when snapshots are renamed.",
    )
    preprodSizeEnabledByCustomer = serializers.BooleanField(
        required=False,
        allow_null=True,
        help_text="Enable preprod size analysis. Can be updated with **`project:read`** permission.",
    )
    preprodDistributionEnabledByCustomer = serializers.BooleanField(
        required=False,
        allow_null=True,
        help_text="Enable preprod build distribution. Can be updated with **`project:read`** permission.",
    )
    preprodDistributionPrCommentsEnabledByCustomer = serializers.BooleanField(
        required=False,
        allow_null=True,
        help_text="Post preprod distribution updates as PR comments. Can be updated with **`project:read`** permission.",
    )
    preprodSnapshotPrCommentsEnabled = serializers.BooleanField(
        required=False,
        allow_null=True,
        help_text="Post preprod snapshot changes as PR comments.",
    )
    preprodSnapshotPrCommentsPostOnAdded = serializers.BooleanField(
        required=False,
        allow_null=True,
        help_text="Include added snapshots in preprod snapshot PR comments.",
    )
    preprodSnapshotPrCommentsPostOnRemoved = serializers.BooleanField(
        required=False,
        allow_null=True,
        help_text="Include removed snapshots in preprod snapshot PR comments.",
    )
    preprodSnapshotPrCommentsPostOnChanged = serializers.BooleanField(
        required=False,
        allow_null=True,
        help_text="Include changed snapshots in preprod snapshot PR comments.",
    )
    preprodSnapshotPrCommentsPostOnRenamed = serializers.BooleanField(
        required=False,
        allow_null=True,
        help_text="Include renamed snapshots in preprod snapshot PR comments.",
    )
    preprodSizeEnabledQuery = serializers.CharField(
        required=False,
        allow_null=True,
        help_text="Query selecting which preprod builds are size-analyzed. Can be updated with **`project:read`** permission.",
    )
    preprodDistributionEnabledQuery = serializers.CharField(
        required=False,
        allow_null=True,
        help_text="Query selecting which preprod builds are distributed. Can be updated with **`project:read`** permission.",
    )


@sentry_schema_serializer(
    omit_from_public_schema={
        "options": "Legacy writer for raw project option keys, kept for backward compatibility; "
        "the typed fields on this serializer are the public surface.",
        "seerNightshiftTweaks": "Experimental Seer internals with no stable shape.",
    }
)
class ProjectAdminSerializer(ProjectMemberSerializer):
    name = serializers.CharField(
        help_text="The name for the project",
        max_length=200,
        required=False,
    )
    slug = SentrySerializerSlugField(
        help_text="Uniquely identifies a project and is used for the interface.",
        max_length=PROJECT_SLUG_MAX_LENGTH,
        required=False,
    )
    platform = serializers.CharField(
        help_text="The platform for the project",
        required=False,
        allow_null=True,
        allow_blank=True,
    )

    subjectPrefix = serializers.CharField(
        help_text="Custom prefix for emails from this project.",
        max_length=200,
        allow_blank=True,
        required=False,
    )
    subjectTemplate = serializers.CharField(
        help_text="""The email subject to use (excluding the prefix) for individual alerts. Here are the list of variables you can use:
- `$title`
- `$shortID`
- `$projectID`
- `$orgID`
- `${tag:key}` - such as `${tag:environment}` or `${tag:release}`.""",
        max_length=200,
        required=False,
    )
    resolveAge = EmptyIntegerField(
        required=False,
        allow_null=True,
        help_text="Automatically resolve an issue if it hasn't been seen for this many hours. Set to `0` to disable auto-resolve.",
    )
    highlightContext = HighlightContextField(
        required=False,
        help_text="""A JSON mapping of context types to lists of strings for their keys.
E.g. `{'user': ['id', 'email']}`""",
    )
    highlightTags = ListField(
        child=serializers.CharField(),
        required=False,
        help_text="""A list of strings with tag keys to highlight on this project's issues.
E.g. `['release', 'environment']`""",
    )
    impactAssessmentProjectContext = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=4_000,
        help_text="Customer-provided guidance about the project's user-facing purpose.",
    )
    defaultSlackChannel = SlackDefaultChannelSerializer(
        required=False,
        allow_null=True,
        help_text="The project's default Slack channel. Null falls back to the organization's.",
    )
    digestsMinDelay = serializers.IntegerField(
        required=False,
        min_value=60,
        max_value=3600,
        help_text="Minimum time in seconds to wait before sending an issue digest email.",
    )
    digestsMaxDelay = serializers.IntegerField(
        required=False,
        min_value=60,
        max_value=3600,
        help_text="Maximum time in seconds to wait before sending an issue digest email.",
    )
    securityToken = serializers.RegexField(
        r"^[-a-zA-Z0-9+/=\s]+$",
        required=False,
        max_length=255,
        allow_blank=True,
        help_text="Token sent with security reports (CSP, Expect-CT, HPKP) so Sentry can verify their origin.",
    )
    securityTokenHeader = serializers.RegexField(
        r"^[a-zA-Z0-9_\-]+$",
        required=False,
        max_length=64,
        allow_blank=True,
        help_text="Name of the header carrying the security token on inbound security reports.",
    )
    verifySSL = serializers.BooleanField(
        required=False,
        help_text="Verify SSL certificates when delivering outbound webhooks and service hooks.",
    )

    defaultEnvironment = serializers.CharField(
        required=False,
        allow_null=True,
        allow_blank=True,
        help_text="Environment selected by default when viewing this project.",
    )
    dataScrubber = serializers.BooleanField(
        required=False,
        help_text="Remove known sensitive values from events before storing them.",
    )
    dataScrubberDefaults = serializers.BooleanField(
        required=False,
        help_text="Also scrub Sentry's built-in list of sensitive field names.",
    )
    sensitiveFields = ListField(
        child=serializers.CharField(),
        required=False,
        help_text="Additional field names to scrub from events, beyond the defaults.",
    )
    safeFields = ListField(
        child=serializers.CharField(),
        required=False,
        help_text="Field names to exempt from scrubbing, including the built-in defaults.",
    )
    storeCrashReports = serializers.IntegerField(
        min_value=-1,
        max_value=STORE_CRASH_REPORTS_MAX,
        required=False,
        allow_null=True,
        help_text="Number of native crash report files to store per issue. Use `-1` for unlimited or `0` to store none.",
    )
    relayPiiConfig = serializers.CharField(
        required=False,
        allow_blank=True,
        allow_null=True,
        help_text="Advanced data scrubbing rules, as a JSON string, applied before events are stored.",
    )
    builtinSymbolSources = ListField(
        child=serializers.CharField(),
        required=False,
        help_text="Identifiers of Sentry-hosted symbol sources to use when symbolicating events.",
    )
    symbolSources = serializers.CharField(
        required=False,
        allow_blank=True,
        allow_null=True,
        help_text="Custom symbol sources, as a JSON string, to use when symbolicating events.",
    )
    enableNativeSourceServerMapping = serializers.BooleanField(
        required=False,
        help_text="Apply source server (srcsrv) information from native debug files to symbolicated frames.",
    )
    scrubIPAddresses = serializers.BooleanField(
        required=False,
        help_text="Discard client IP addresses rather than storing them on events.",
    )
    groupingConfig = serializers.CharField(
        required=False,
        allow_blank=True,
        allow_null=True,
        help_text="Identifier of the grouping algorithm used to assign events to issues.",
    )
    groupingEnhancements = serializers.CharField(
        required=False,
        allow_blank=True,
        allow_null=True,
        help_text="Grouping enhancement rules, as a newline-delimited config string, adjusting which stack frames contribute to an issue.",
    )
    fingerprintingRules = serializers.CharField(
        required=False,
        allow_blank=True,
        allow_null=True,
        help_text="Fingerprinting rules, as a newline-delimited config string, controlling how events are grouped into issues.",
    )
    secondaryGroupingConfig = serializers.CharField(
        required=False,
        allow_blank=True,
        allow_null=True,
        help_text="Grouping algorithm run alongside the primary one during a grouping migration.",
    )
    secondaryGroupingExpiry = serializers.IntegerField(
        min_value=1,
        required=False,
        allow_null=True,
        help_text="Unix timestamp after which the secondary grouping algorithm stops running.",
    )
    scrapeJavaScript = serializers.BooleanField(
        required=False,
        help_text="Allow Sentry to fetch source files and source maps from your servers.",
    )
    enableAutoReleaseCreation = serializers.BooleanField(
        required=False,
        help_text="Automatically create releases from ingested events. When disabled, releases must be created manually (e.g. via the Sentry CLI).",
    )
    allowedDomains = EmptyListField(
        child=OriginField(allow_blank=True),
        required=False,
        help_text="Origins permitted to send events to this project. Use `*` to allow any.",
    )

    copy_from_project = serializers.IntegerField(
        required=False,
        help_text="ID of a project whose settings, teams, and keys should be copied into this one.",
    )
    dynamicSamplingBiases = DynamicSamplingBiasSerializer(
        required=False,
        many=True,
        help_text="Per-bias toggles adjusting which transactions dynamic sampling favors retaining.",
    )
    tempestFetchScreenshots = serializers.BooleanField(
        required=False,
        help_text="Fetch screenshots attached to console crash reports. Requires the Tempest feature.",
    )
    scmSourceContextEnabled = serializers.BooleanField(
        required=False,
        help_text="Enable on-demand source context fetching from SCM integrations for stack traces.",
    )

    # DO NOT ADD MORE TO OPTIONS
    # Each param should be a field in the serializer like above.
    # Keeping options here for backward compatibility but removing it from documentation.
    options = serializers.DictField(
        required=False,
    )
    debugFilesRole = serializers.ChoiceField(
        choices=roles.get_choices(),
        required=False,
        allow_null=True,
        help_text="The role required to download debug information files, ProGuard mappings and source maps. If not set, inherits from organization setting.",
    )

    def validate(self, data: dict[str, int | None]) -> dict[str, int | None]:
        max_delay = (
            data["digestsMaxDelay"]
            if "digestsMaxDelay" in data
            else self.context["project"].get_option("digests:mail:maximum_delay")
        )
        min_delay = (
            data["digestsMinDelay"]
            if "digestsMinDelay" in data
            else self.context["project"].get_option("digests:mail:minimum_delay")
        )

        if min_delay is not None and max_delay and max_delay is not None and min_delay > max_delay:
            raise serializers.ValidationError(
                {"digestsMinDelay": "The minimum delay on digests must be lower than the maximum."}
            )

        return data

    def validate_allowedDomains(self, value: list[str]) -> list[str]:
        value = list(filter(bool, value))
        if len(value) == 0:
            raise serializers.ValidationError(
                "Empty value will block all requests, use * to accept from all domains"
            )
        return value

    def validate_slug(self, slug: str) -> str:
        if slug in RESERVED_PROJECT_SLUGS:
            raise serializers.ValidationError(f'The slug "{slug}" is reserved and not allowed.')
        project = self.context["project"]
        other = (
            Project.objects.filter(slug=slug, organization=project.organization)
            .exclude(id=project.id)
            .get_or_none()
        )
        if other is not None:
            raise serializers.ValidationError(
                "Another project (%s) is already using that slug" % other.name
            )
        return slug

    def validate_relayPiiConfig(self, value: str | None) -> str | None:
        organization = self.context["project"].organization
        return validate_pii_config_update(organization, value)

    def validate_builtinSymbolSources(self, value: list[str]) -> list[str]:
        return value

    def validate_symbolSources(self, sources_json: str) -> str:
        if not sources_json:
            return sources_json

        from sentry import features

        organization = self.context["project"].organization
        request = self.context["request"]

        try:
            # We should really only grab and parse if there are sources in sources_json whose
            # secrets are set to {"hidden-secret":true}
            orig_sources = parse_sources(
                self.context["project"].get_option("sentry:symbol_sources"),
                filter_appconnect=True,
            )
            sources = parse_backfill_sources(sources_json.strip(), orig_sources)
        except InvalidSourcesError as e:
            raise serializers.ValidationError(str(e))

        # If no sources are added or modified, we're either only deleting sources or doing nothing.
        # This is always allowed.
        added_or_modified_sources = [s for s in sources if s not in orig_sources]
        if not added_or_modified_sources:
            return orjson.dumps(sources).decode() if sources else ""

        if any(s.get("type") == "azure" for s in added_or_modified_sources) and not features.has(
            "organizations:azure-symbol-sources", organization, actor=request.user
        ):
            raise serializers.ValidationError("Azure symbol sources are not enabled.")

        # All modified sources should get a new UUID, as a way to invalidate caches.
        # Downstream symbolicator uses this ID as part of a cache key, so assigning
        # a new ID does have the following effects/tradeoffs:
        # * negative cache entries (eg auth errors) are retried immediately.
        # * positive caches are re-fetches as well, making it less effective.
        for source in added_or_modified_sources:
            source["id"] = str(uuid4())

        sources_json = orjson.dumps(sources).decode() if sources else ""

        # Adding sources is only allowed if custom symbol sources are enabled.
        has_sources = features.has(
            "organizations:custom-symbol-sources", organization, actor=request.user
        )

        if not has_sources:
            raise serializers.ValidationError(
                "Organization is not allowed to set custom symbol sources"
            )

        return sources_json

    def validate_groupingEnhancements(self, value: str | None) -> str | None:
        if not value:
            return value

        try:
            EnhancementsConfig.from_rules_text(value)
        except InvalidEnhancerConfig as e:
            raise serializers.ValidationError(str(e))

        return value

    # TODO: Once these have been in place for a while we can probably remove them
    def validate_groupingConfig(self, value: object) -> None:
        raise serializers.ValidationError("Grouping config cannot be manually set.")

    def validate_secondaryGroupingConfig(self, value: object) -> None:
        raise serializers.ValidationError("Secondary grouping config cannot be manually set.")

    def validate_secondaryGroupingExpiry(self, value: object) -> None:
        raise serializers.ValidationError("Secondary grouping expiry cannot be manually set.")

    def validate_fingerprintingRules(self, value: str | None) -> str | None:
        if not value:
            return value

        try:
            FingerprintingConfig.from_config_string(value)
        except InvalidFingerprintingConfig as e:
            raise serializers.ValidationError(str(e))

        return value

    def validate_copy_from_project(self, other_project_id: int) -> int:
        try:
            other_project = Project.objects.filter(
                id=other_project_id, organization_id=self.context["project"].organization_id
            ).prefetch_related("teams")[0]
        except IndexError:
            raise serializers.ValidationError("Project to copy settings from not found.")

        request = self.context["request"]
        if not request.access.has_project_access(other_project):
            raise serializers.ValidationError(
                "Project settings cannot be copied from a project you do not have access to."
            )

        for project_team in other_project.projectteam_set.all():
            if not request.access.has_team_scope(project_team.team, "team:write"):
                raise serializers.ValidationError(
                    "Project settings cannot be copied from a project with a team you do not have write access to."
                )

        return other_project_id

    def validate_platform(self, value: str) -> str:
        if Project.is_valid_platform(value):
            return value
        raise serializers.ValidationError("Invalid platform")

    def validate_sensitiveFields(self, value: list[str]) -> list[str]:
        if sum(map(len, value)) > MAX_SENSITIVE_FIELD_CHARS:
            raise serializers.ValidationError("List of sensitive fields is too long.")
        return value

    def validate_safeFields(self, value: list[str]) -> list[str]:
        return validate_pii_selectors(value)

    def validate_options(self, value: dict[str, object]) -> dict[str, object]:
        # The legacy options writer stores these keys as-is and they end up in the Relay
        # project config, so they need the same checks as relayPiiConfig, sensitiveFields
        # and safeFields.
        if "sentry:relay_pii_config" in value:
            pii_config = value["sentry:relay_pii_config"]
            if not isinstance(pii_config, str):
                raise serializers.ValidationError(
                    {"sentry:relay_pii_config": "Expected a JSON string."}
                )
            try:
                self.validate_relayPiiConfig(pii_config.strip())
            except serializers.ValidationError as e:
                raise serializers.ValidationError({"sentry:relay_pii_config": e.detail})

        for key, validator in (
            ("sentry:sensitive_fields", self.validate_sensitiveFields),
            ("sentry:safe_fields", self.validate_safeFields),
        ):
            if key not in value:
                continue
            fields = value[key]
            if not isinstance(fields, list) or not all(isinstance(f, str) for f in fields):
                raise serializers.ValidationError({key: "Expected a list of strings."})
            normalized = [f.strip().lower() for f in fields]
            if not all(normalized):
                raise serializers.ValidationError({key: "Empty values are not allowed."})
            try:
                validator(normalized)
            except serializers.ValidationError as e:
                raise serializers.ValidationError({key: e.detail})

        return value

    def validate_tempestFetchScreenshots(self, value: bool) -> bool:
        organization = self.context["project"].organization
        if not has_tempest_access(organization):
            raise serializers.ValidationError(
                "Organization does not have the tempest feature enabled."
            )
        return value

    def validate_impactAssessmentProjectContext(self, value: str) -> str:
        organization = self.context["project"].organization
        if not features.has("organizations:seer-impact-assessment", organization):
            raise serializers.ValidationError(
                "Organization does not have the impact assessment feature enabled."
            )
        return value

    def validate_defaultSlackChannel(
        self, value: dict[str, Any] | None
    ) -> SlackDefaultChannel | None:
        organization = self.context["project"].organization
        if not features.has(
            SLACK_DEFAULT_CHANNEL_FEATURE, organization, actor=self.context["request"].user
        ):
            raise serializers.ValidationError("This organization can't set a default channel.")
        if value is None:
            return None
        return build_default_channel(
            organization_id=organization.id,
            integration_id=value["integrationId"],
            channel_id=value["channelId"],
            project_id=self.context["project"].id,
        )

    def validate_debugFilesRole(self, value: str | None) -> str | None:
        if value is None:
            return value

        try:
            roles.get(value)
        except KeyError:
            raise serializers.ValidationError("Invalid role")
        return value


class RelaxedProjectPermission(ProjectPermission):
    scope_map = {
        "GET": ["project:read", "project:write", "project:admin", "project_meta:read"],
        "POST": ["project:write", "project:admin"],
        # PUT checks for permissions based on fields
        "PUT": ["project:read", "project:write", "project:admin"],
        "DELETE": ["project:admin"],
    }


class RelaxedProjectAndStaffPermission(StaffPermissionMixin, RelaxedProjectPermission):
    pass


class _ProjectDetailsResponse(DetailedProjectResponse):
    """`DetailedProjectResponse` plus the endpoint-level extra the handler
    appends post-serialize via `?expand=hasAlertIntegration`."""

    hasAlertIntegrationInstalled: NotRequired[bool]


@extend_schema(tags=["Projects"])
@cell_silo_endpoint
class ProjectDetailsEndpoint(ProjectEndpoint):
    publish_status = {
        "DELETE": ApiPublishStatus.PUBLIC,
        "GET": ApiPublishStatus.PUBLIC,
        "PUT": ApiPublishStatus.PUBLIC,
    }
    idempotent_methods = frozenset()
    permission_classes = (RelaxedProjectAndStaffPermission,)

    def _get_unresolved_count(self, project: Project) -> int:
        queryset = Group.objects.filter(status=GroupStatus.UNRESOLVED, project=project)

        resolve_age = project.get_option("sentry:resolve_age", None)
        if resolve_age:
            cutoff = timezone.now() - timedelta(hours=int(resolve_age))
            recently_reopened = Exists(
                Activity.objects.get_recent_unresolved_activities(project.id, cutoff).filter(
                    group_id=OuterRef("id")
                )
            )
            queryset = queryset.filter(Q(last_seen__gt=cutoff) | recently_reopened)

        return queryset.count()

    @extend_schema(
        operation_id="getProject",
        summary="Retrieve a Project",
        parameters=[GlobalParams.ORG_ID_OR_SLUG, GlobalParams.PROJECT_ID_OR_SLUG],
        request=None,
        responses={
            200: DetailedProjectSerializer,
            400: RESPONSE_BAD_REQUEST,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=ProjectExamples.DETAILED_PROJECT,
    )
    def get(
        self, request: Request, project: Project
    ) -> Response[_ProjectDetailsResponse] | Response[ValidationErrorResponse]:
        """
        Return details on an individual project.
        """
        collapse = request.GET.getlist("collapse", [])
        data: _ProjectDetailsResponse = serialize(
            project,
            request.user,
            DetailedProjectSerializer(collapse=collapse),
            access=request.access,
        )

        # TODO: should switch to expand and move logic into the serializer
        include = set(filter(bool, request.GET.get("include", "").split(",")))
        if "stats" in include:
            data["stats"] = {"unresolved": self._get_unresolved_count(project)}

        expand = request.GET.getlist("expand", [])
        if "hasAlertIntegration" in expand:
            data["hasAlertIntegrationInstalled"] = has_alert_integration(project)

        # Dynamic Sampling Logic
        if has_dynamic_sampling(project.organization):
            ds_bias_serializer = DynamicSamplingBiasSerializer(
                data=get_user_biases(project.get_option("sentry:dynamic_sampling_biases", None)),
                many=True,
            )
            if not ds_bias_serializer.is_valid():
                return Response(as_validation_errors(ds_bias_serializer), status=400)
            biases: list[dict[str, str | bool]] = list(ds_bias_serializer.data)
            data["dynamicSamplingBiases"] = biases
        else:
            data["dynamicSamplingBiases"] = None

        return Response(data)

    @extend_schema(
        operation_id="updateProject",
        summary="Update a Project",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            GlobalParams.PROJECT_ID_OR_SLUG,
        ],
        request=ProjectAdminSerializer,
        responses={
            200: DetailedProjectSerializer,
            400: RESPONSE_BAD_REQUEST,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
            409: RESPONSE_CONFLICT,
        },
        examples=ProjectExamples.DETAILED_PROJECT,
    )
    def put(
        self, request: Request, project: Project
    ) -> (
        Response[_ProjectDetailsResponse]
        | Response[None]
        | Response[DetailResponse]
        | Response[ValidationErrorResponse]
    ):
        """
        Update various attributes and configurable settings for the given project.

        Note that solely having the **`project:read`** scope restricts updatable settings to
        `isBookmarked`, `autofixAutomationTuning`, `seerScannerAutomation`,
        `preprodSizeStatusChecksEnabled`, `preprodSizeStatusChecksRules`,
        `preprodSizePrCommentsEnabled`, `preprodSizePrCommentsRules`,
        `preprodSizeEnabledQuery`, `preprodDistributionEnabledQuery`,
        `preprodSizeEnabledByCustomer`, `preprodDistributionEnabledByCustomer`,
        and `preprodDistributionPrCommentsEnabledByCustomer`.
        """
        if not request.user.is_authenticated:
            return Response(status=status.HTTP_400_BAD_REQUEST)

        old_data = serialize(project, request.user, DetailedProjectSerializer())
        has_elevated_scopes = request.access and (
            request.access.has_scope("project:write")
            or request.access.has_scope("project:admin")
            or request.access.has_any_project_scope(project, ["project:write", "project:admin"])
        )

        if has_elevated_scopes:
            serializer_cls: type[ProjectMemberSerializer] = ProjectAdminSerializer
        else:
            serializer_cls = ProjectMemberSerializer

        serializer = serializer_cls(
            data=request.data, partial=True, context={"project": project, "request": request}
        )
        serializer.is_valid()

        result = serializer.validated_data

        if result.get("dynamicSamplingBiases") and not (has_dynamic_sampling(project.organization)):
            return Response(
                {"detail": "dynamicSamplingBiases is not a valid field"},
                status=403,
            )
        if not serializer.is_valid():
            return Response(as_validation_errors(serializer), status=400)

        if not has_elevated_scopes:
            for key in ProjectAdminSerializer().fields.keys():
                if request.data.get(key) and not result.get(key):
                    return Response(
                        {"detail": "You do not have permission to perform this action."},
                        status=403,
                    )
        changed = False
        changed_proj_settings: dict[str, object] = {}

        old_slug = None
        if result.get("slug"):
            old_slug = project.slug
            project.slug = result["slug"]
            changed = True
            changed_proj_settings["new_slug"] = project.slug
            changed_proj_settings["old_slug"] = old_slug

        if result.get("name"):
            project.name = result["name"]
            changed = True
            changed_proj_settings["new_project"] = project.name

        if result.get("platform"):
            project.platform = result["platform"]
            changed = True

        if changed:
            project.save()
            if old_slug:
                ProjectRedirect.record(project, old_slug)

        # Bookmarks are per user: skipped without one, like token callers always were.
        bookmark_user_id = acting_user_id(request.user)
        if bookmark_user_id is not None:
            if result.get("isBookmarked"):
                try:
                    with transaction.atomic(router.db_for_write(ProjectBookmark)):
                        ProjectBookmark.objects.create(
                            project_id=project.id, user_id=bookmark_user_id
                        )
                except IntegrityError:
                    pass
            elif result.get("isBookmarked") is False:
                ProjectBookmark.objects.filter(
                    project_id=project.id, user_id=bookmark_user_id
                ).delete()

        if result.get("digestsMinDelay"):
            project.update_option("digests:mail:minimum_delay", result["digestsMinDelay"])
        if result.get("digestsMaxDelay"):
            project.update_option("digests:mail:maximum_delay", result["digestsMaxDelay"])
        if result.get("subjectPrefix") is not None:
            if project.update_option("mail:subject_prefix", result["subjectPrefix"]):
                changed_proj_settings["mail:subject_prefix"] = result["subjectPrefix"]
        if result.get("subjectTemplate"):
            project.update_option("mail:subject_template", result["subjectTemplate"])
        if result.get("scrubIPAddresses") is not None:
            if project.update_option("sentry:scrub_ip_address", result["scrubIPAddresses"]):
                changed_proj_settings["sentry:scrub_ip_address"] = result["scrubIPAddresses"]
        if result.get("groupingEnhancements") is not None:
            if project.update_option(
                "sentry:grouping_enhancements", result["groupingEnhancements"]
            ):
                changed_proj_settings["sentry:grouping_enhancements"] = result[
                    "groupingEnhancements"
                ]
        if result.get("fingerprintingRules") is not None:
            if project.update_option("sentry:fingerprinting_rules", result["fingerprintingRules"]):
                changed_proj_settings["sentry:fingerprinting_rules"] = result["fingerprintingRules"]
        if result.get("securityToken") is not None:
            if project.update_option("sentry:token", result["securityToken"]):
                changed_proj_settings["sentry:token"] = "[Filtered]"
        if result.get("securityTokenHeader") is not None:
            if project.update_option("sentry:token_header", result["securityTokenHeader"]):
                changed_proj_settings["sentry:token_header"] = result["securityTokenHeader"]
        if result.get("verifySSL") is not None:
            if project.update_option("sentry:verify_ssl", result["verifySSL"]):
                changed_proj_settings["sentry:verify_ssl"] = result["verifySSL"]
        if result.get("dataScrubber") is not None:
            if project.update_option("sentry:scrub_data", result["dataScrubber"]):
                changed_proj_settings["sentry:scrub_data"] = result["dataScrubber"]
        if result.get("dataScrubberDefaults") is not None:
            if project.update_option("sentry:scrub_defaults", result["dataScrubberDefaults"]):
                changed_proj_settings["sentry:scrub_defaults"] = result["dataScrubberDefaults"]
        if result.get("sensitiveFields") is not None:
            if project.update_option("sentry:sensitive_fields", result["sensitiveFields"]):
                changed_proj_settings["sentry:sensitive_fields"] = result["sensitiveFields"]
        if result.get("safeFields") is not None:
            if project.update_option("sentry:safe_fields", result["safeFields"]):
                changed_proj_settings["sentry:safe_fields"] = result["safeFields"]
        if result.get("highlightContext") is not None:
            if project.update_option("sentry:highlight_context", result["highlightContext"]):
                changed_proj_settings["sentry:highlight_context"] = result["highlightContext"]
        if result.get("highlightTags") is not None:
            if project.update_option("sentry:highlight_tags", result["highlightTags"]):
                changed_proj_settings["sentry:highlight_tags"] = result["highlightTags"]
        if "impactAssessmentProjectContext" in result:
            context = result["impactAssessmentProjectContext"] or None
            old_context = project.get_option("sentry:impact_assessment_project_context") or None
            if old_context != context:
                if context:
                    project.update_option("sentry:impact_assessment_project_context", context)
                else:
                    project.delete_option("sentry:impact_assessment_project_context")
                changed_proj_settings["old_impact_assessment_project_context"] = old_context
                changed_proj_settings["new_impact_assessment_project_context"] = context
        if "defaultSlackChannel" in result:
            channel = result["defaultSlackChannel"]
            old_channel = project.get_option(SLACK_DEFAULT_CHANNEL_OPTION)
            if old_channel != channel:
                if channel:
                    project.update_option(SLACK_DEFAULT_CHANNEL_OPTION, channel)
                else:
                    project.delete_option(SLACK_DEFAULT_CHANNEL_OPTION)
                changed_proj_settings[SLACK_DEFAULT_CHANNEL_OPTION] = channel
        if "storeCrashReports" in result:
            if project.get_option("sentry:store_crash_reports") != result["storeCrashReports"]:
                changed_proj_settings["sentry:store_crash_reports"] = result["storeCrashReports"]
                if result["storeCrashReports"] is None:
                    project.delete_option("sentry:store_crash_reports")
                else:
                    project.update_option("sentry:store_crash_reports", result["storeCrashReports"])
        if result.get("relayPiiConfig") is not None:
            if project.update_option("sentry:relay_pii_config", result["relayPiiConfig"]):
                changed_proj_settings["sentry:relay_pii_config"] = (
                    result["relayPiiConfig"].strip() or None
                )
        if result.get("builtinSymbolSources") is not None:
            if project.update_option(
                "sentry:builtin_symbol_sources", result["builtinSymbolSources"]
            ):
                changed_proj_settings["sentry:builtin_symbol_sources"] = result[
                    "builtinSymbolSources"
                ]
        if result.get("symbolSources") is not None:
            if project.update_option("sentry:symbol_sources", result["symbolSources"]):
                # Redact secrets so they don't get logged directly to the Audit Log
                sources_json = result["symbolSources"] or None
                try:
                    sources = parse_sources(sources_json, filter_appconnect=True)
                except Exception:
                    sources = []
                redacted_sources = redact_source_secrets(sources)
                changed_proj_settings["sentry:symbol_sources"] = redacted_sources
        if "defaultEnvironment" in result:
            if result["defaultEnvironment"] is None:
                project.delete_option("sentry:default_environment")
            else:
                project.update_option("sentry:default_environment", result["defaultEnvironment"])
        # resolveAge can be None
        if "resolveAge" in result:
            if project.update_option(
                "sentry:resolve_age",
                0 if result.get("resolveAge") is None else int(result["resolveAge"]),
            ):
                changed_proj_settings["sentry:resolve_age"] = result["resolveAge"]
        if result.get("scrapeJavaScript") is not None:
            if project.update_option("sentry:scrape_javascript", result["scrapeJavaScript"]):
                changed_proj_settings["sentry:scrape_javascript"] = result["scrapeJavaScript"]
        if result.get("enableAutoReleaseCreation") is not None:
            if project.update_option(
                "sentry:enable_auto_release_creation", result["enableAutoReleaseCreation"]
            ):
                changed_proj_settings["sentry:enable_auto_release_creation"] = result[
                    "enableAutoReleaseCreation"
                ]
        if result.get("allowedDomains"):
            if project.update_option("sentry:origins", result["allowedDomains"]):
                changed_proj_settings["sentry:origins"] = result["allowedDomains"]
        if result.get("tempestFetchScreenshots") is not None:
            if project.update_option(
                "sentry:tempest_fetch_screenshots", result["tempestFetchScreenshots"]
            ):
                changed_proj_settings["sentry:tempest_fetch_screenshots"] = result[
                    "tempestFetchScreenshots"
                ]
        if result.get("scmSourceContextEnabled") is not None:
            if project.update_option(
                "sentry:scm_source_context_enabled", result["scmSourceContextEnabled"]
            ):
                changed_proj_settings["sentry:scm_source_context_enabled"] = result[
                    "scmSourceContextEnabled"
                ]
        if result.get("enableNativeSourceServerMapping") is not None:
            if project.update_option(
                "sentry:enable_native_source_server_mapping",
                result["enableNativeSourceServerMapping"],
            ):
                changed_proj_settings["sentry:enable_native_source_server_mapping"] = result[
                    "enableNativeSourceServerMapping"
                ]
        if "dynamicSamplingBiases" in result:
            updated_biases = get_user_biases(user_set_biases=result["dynamicSamplingBiases"])
            if project.update_option("sentry:dynamic_sampling_biases", updated_biases):
                changed_proj_settings["sentry:dynamic_sampling_biases"] = result[
                    "dynamicSamplingBiases"
                ]

        if result.get("autofixAutomationTuning") is not None:
            if project.update_option(
                "sentry:autofix_automation_tuning", result["autofixAutomationTuning"]
            ):
                changed_proj_settings["sentry:autofix_automation_tuning"] = result[
                    "autofixAutomationTuning"
                ]
        if result.get("seerScannerAutomation") is not None:
            if project.update_option(
                "sentry:seer_scanner_automation", result["seerScannerAutomation"]
            ):
                changed_proj_settings["sentry:seer_scanner_automation"] = result[
                    "seerScannerAutomation"
                ]
        if "seerNightshiftTweaks" in result:
            if project.update_option(
                "sentry:seer_nightshift_tweaks", result["seerNightshiftTweaks"]
            ):
                changed_proj_settings["sentry:seer_nightshift_tweaks"] = result[
                    "seerNightshiftTweaks"
                ]
        if result.get("preprodSizeStatusChecksEnabled") is not None:
            if project.update_option(
                "sentry:preprod_size_status_checks_enabled",
                result["preprodSizeStatusChecksEnabled"],
            ):
                changed_proj_settings["sentry:preprod_size_status_checks_enabled"] = result[
                    "preprodSizeStatusChecksEnabled"
                ]
        if result.get("preprodSizeStatusChecksRules") is not None:
            if project.update_option(
                "sentry:preprod_size_status_checks_rules",
                result["preprodSizeStatusChecksRules"],
            ):
                changed_proj_settings["sentry:preprod_size_status_checks_rules"] = result[
                    "preprodSizeStatusChecksRules"
                ]
        if result.get("preprodSizePrCommentsEnabled") is not None:
            if project.update_option(
                "sentry:preprod_size_pr_comments_enabled",
                result["preprodSizePrCommentsEnabled"],
            ):
                changed_proj_settings["sentry:preprod_size_pr_comments_enabled"] = result[
                    "preprodSizePrCommentsEnabled"
                ]
        if result.get("preprodSizePrCommentsRules") is not None:
            if project.update_option(
                "sentry:preprod_size_pr_comments_rules",
                result["preprodSizePrCommentsRules"],
            ):
                changed_proj_settings["sentry:preprod_size_pr_comments_rules"] = result[
                    "preprodSizePrCommentsRules"
                ]

        if "preprodSizeEnabledByCustomer" in result:
            if project.update_option(
                "sentry:preprod_size_enabled_by_customer", result["preprodSizeEnabledByCustomer"]
            ):
                changed_proj_settings["sentry:preprod_size_enabled_by_customer"] = result[
                    "preprodSizeEnabledByCustomer"
                ]
        if "preprodSizeEnabledQuery" in result:
            if project.update_option(
                "sentry:preprod_size_enabled_query",
                coerce_to_string_or_none(result["preprodSizeEnabledQuery"]),
            ):
                changed_proj_settings["sentry:preprod_size_enabled_query"] = result[
                    "preprodSizeEnabledQuery"
                ]
        if "preprodDistributionEnabledByCustomer" in result:
            if project.update_option(
                "sentry:preprod_distribution_enabled_by_customer",
                result["preprodDistributionEnabledByCustomer"],
            ):
                changed_proj_settings["sentry:preprod_distribution_enabled_by_customer"] = result[
                    "preprodDistributionEnabledByCustomer"
                ]
        if "preprodDistributionEnabledQuery" in result:
            if project.update_option(
                "sentry:preprod_distribution_enabled_query",
                coerce_to_string_or_none(result["preprodDistributionEnabledQuery"]),
            ):
                changed_proj_settings["sentry:preprod_distribution_enabled_query"] = result[
                    "preprodDistributionEnabledQuery"
                ]
        if result.get("preprodSnapshotStatusChecksEnabled") is not None:
            if project.update_option(
                "sentry:preprod_snapshot_status_checks_enabled",
                result["preprodSnapshotStatusChecksEnabled"],
            ):
                changed_proj_settings["sentry:preprod_snapshot_status_checks_enabled"] = result[
                    "preprodSnapshotStatusChecksEnabled"
                ]
        if result.get("preprodSnapshotStatusChecksFailOnAdded") is not None:
            if project.update_option(
                "sentry:preprod_snapshot_status_checks_fail_on_added",
                result["preprodSnapshotStatusChecksFailOnAdded"],
            ):
                changed_proj_settings["sentry:preprod_snapshot_status_checks_fail_on_added"] = (
                    result["preprodSnapshotStatusChecksFailOnAdded"]
                )
        if result.get("preprodSnapshotStatusChecksFailOnRemoved") is not None:
            if project.update_option(
                "sentry:preprod_snapshot_status_checks_fail_on_removed",
                result["preprodSnapshotStatusChecksFailOnRemoved"],
            ):
                changed_proj_settings["sentry:preprod_snapshot_status_checks_fail_on_removed"] = (
                    result["preprodSnapshotStatusChecksFailOnRemoved"]
                )
        if result.get("preprodSnapshotStatusChecksFailOnChanged") is not None:
            if project.update_option(
                "sentry:preprod_snapshot_status_checks_fail_on_changed",
                result["preprodSnapshotStatusChecksFailOnChanged"],
            ):
                changed_proj_settings["sentry:preprod_snapshot_status_checks_fail_on_changed"] = (
                    result["preprodSnapshotStatusChecksFailOnChanged"]
                )
        if result.get("preprodSnapshotStatusChecksFailOnRenamed") is not None:
            if project.update_option(
                "sentry:preprod_snapshot_status_checks_fail_on_renamed",
                result["preprodSnapshotStatusChecksFailOnRenamed"],
            ):
                changed_proj_settings["sentry:preprod_snapshot_status_checks_fail_on_renamed"] = (
                    result["preprodSnapshotStatusChecksFailOnRenamed"]
                )
        if "preprodDistributionPrCommentsEnabledByCustomer" in result:
            if project.update_option(
                "sentry:preprod_distribution_pr_comments_enabled_by_customer",
                result["preprodDistributionPrCommentsEnabledByCustomer"],
            ):
                changed_proj_settings[
                    "sentry:preprod_distribution_pr_comments_enabled_by_customer"
                ] = result["preprodDistributionPrCommentsEnabledByCustomer"]
        if "preprodSnapshotPrCommentsEnabled" in result:
            if project.update_option(
                "sentry:preprod_snapshot_pr_comments_enabled",
                result["preprodSnapshotPrCommentsEnabled"],
            ):
                changed_proj_settings["sentry:preprod_snapshot_pr_comments_enabled"] = result[
                    "preprodSnapshotPrCommentsEnabled"
                ]
        if "preprodSnapshotPrCommentsPostOnAdded" in result:
            if project.update_option(
                "sentry:preprod_snapshot_pr_comments_post_on_added",
                result["preprodSnapshotPrCommentsPostOnAdded"],
            ):
                changed_proj_settings["sentry:preprod_snapshot_pr_comments_post_on_added"] = result[
                    "preprodSnapshotPrCommentsPostOnAdded"
                ]
        if "preprodSnapshotPrCommentsPostOnRemoved" in result:
            if project.update_option(
                "sentry:preprod_snapshot_pr_comments_post_on_removed",
                result["preprodSnapshotPrCommentsPostOnRemoved"],
            ):
                changed_proj_settings["sentry:preprod_snapshot_pr_comments_post_on_removed"] = (
                    result["preprodSnapshotPrCommentsPostOnRemoved"]
                )
        if "preprodSnapshotPrCommentsPostOnChanged" in result:
            if project.update_option(
                "sentry:preprod_snapshot_pr_comments_post_on_changed",
                result["preprodSnapshotPrCommentsPostOnChanged"],
            ):
                changed_proj_settings["sentry:preprod_snapshot_pr_comments_post_on_changed"] = (
                    result["preprodSnapshotPrCommentsPostOnChanged"]
                )
        if "preprodSnapshotPrCommentsPostOnRenamed" in result:
            if project.update_option(
                "sentry:preprod_snapshot_pr_comments_post_on_renamed",
                result["preprodSnapshotPrCommentsPostOnRenamed"],
            ):
                changed_proj_settings["sentry:preprod_snapshot_pr_comments_post_on_renamed"] = (
                    result["preprodSnapshotPrCommentsPostOnRenamed"]
                )
        if "debugFilesRole" in result:
            if result["debugFilesRole"] is None:
                project.delete_option("sentry:debug_files_role")
                changed_proj_settings["sentry:debug_files_role"] = None
            else:
                if project.update_option("sentry:debug_files_role", result["debugFilesRole"]):
                    changed_proj_settings["sentry:debug_files_role"] = result["debugFilesRole"]

        if has_elevated_scopes:
            options = result.get("options", {})
            if "sentry:origins" in options:
                project.update_option(
                    "sentry:origins", clean_newline_inputs(options["sentry:origins"])
                )
            if "sentry:resolve_age" in options:
                project.update_option("sentry:resolve_age", int(options["sentry:resolve_age"]))
            if "sentry:scrub_data" in options:
                project.update_option("sentry:scrub_data", bool(options["sentry:scrub_data"]))
            if "sentry:scrub_defaults" in options:
                project.update_option(
                    "sentry:scrub_defaults", bool(options["sentry:scrub_defaults"])
                )
            if "sentry:safe_fields" in options:
                project.update_option(
                    "sentry:safe_fields",
                    [s.strip().lower() for s in options["sentry:safe_fields"]],
                )
            if "sentry:store_crash_reports" in options:
                project.update_option(
                    "sentry:store_crash_reports",
                    convert_crashreport_count(
                        options["sentry:store_crash_reports"], allow_none=True
                    ),
                )
            if "sentry:relay_pii_config" in options:
                project.update_option(
                    "sentry:relay_pii_config",
                    options["sentry:relay_pii_config"].strip() or None,
                )
            if "sentry:sensitive_fields" in options:
                project.update_option(
                    "sentry:sensitive_fields",
                    [s.strip().lower() for s in options["sentry:sensitive_fields"]],
                )
            if "sentry:scrub_ip_address" in options:
                project.update_option(
                    "sentry:scrub_ip_address", bool(options["sentry:scrub_ip_address"])
                )
            if "sentry:grouping_config" in options:
                project.update_option("sentry:grouping_config", options["sentry:grouping_config"])
            if "sentry:fingerprinting_rules" in options:
                project.update_option(
                    "sentry:fingerprinting_rules", options["sentry:fingerprinting_rules"]
                )
            if "mail:subject_prefix" in options:
                project.update_option("mail:subject_prefix", options["mail:subject_prefix"])
            if "sentry:default_environment" in options:
                project.update_option(
                    "sentry:default_environment", options["sentry:default_environment"]
                )
            if "sentry:csp_ignored_sources_defaults" in options:
                project.update_option(
                    "sentry:csp_ignored_sources_defaults",
                    bool(options["sentry:csp_ignored_sources_defaults"]),
                )
            if "sentry:csp_ignored_sources" in options:
                project.update_option(
                    "sentry:csp_ignored_sources",
                    clean_newline_inputs(options["sentry:csp_ignored_sources"]),
                )
            if "sentry:blacklisted_ips" in options:
                project.update_option(
                    "sentry:blacklisted_ips",
                    clean_newline_inputs(options["sentry:blacklisted_ips"]),
                )
            if "feedback:branding" in options:
                project.update_option(
                    "feedback:branding", "1" if options["feedback:branding"] else "0"
                )
            if "sentry:replay_rage_click_issues" in options:
                project.update_option(
                    "sentry:replay_rage_click_issues",
                    bool(options["sentry:replay_rage_click_issues"]),
                )
            if "sentry:replay_hydration_error_issues" in options:
                project.update_option(
                    "sentry:replay_hydration_error_issues",
                    bool(options["sentry:replay_hydration_error_issues"]),
                )
            if "sentry:feedback_user_report_notifications" in options:
                project.update_option(
                    "sentry:feedback_user_report_notifications",
                    bool(options["sentry:feedback_user_report_notifications"]),
                )
            if "sentry:feedback_ai_spam_detection" in options:
                project.update_option(
                    "sentry:feedback_ai_spam_detection",
                    bool(options["sentry:feedback_ai_spam_detection"]),
                )
            if "sentry:toolbar_allowed_origins" in options:
                project.update_option(
                    "sentry:toolbar_allowed_origins",
                    clean_newline_inputs(options["sentry:toolbar_allowed_origins"]),
                )
            if "sentry:relay_automatic_json_expansion" in options:
                project.update_option(
                    "sentry:relay_automatic_json_expansion",
                    bool(options["sentry:relay_automatic_json_expansion"]),
                )
            if "filters:react-hydration-errors" in options:
                project.update_option(
                    "filters:react-hydration-errors",
                    "1" if bool(options["filters:react-hydration-errors"]) else "0",
                )
            if "filters:chunk-load-error" in options:
                project.update_option(
                    "filters:chunk-load-error",
                    "1" if bool(options["filters:chunk-load-error"]) else "0",
                )
            if "filters:blacklisted_ips" in options:
                project.update_option(
                    "sentry:blacklisted_ips",
                    clean_newline_inputs(options["filters:blacklisted_ips"]),
                )
            updated_by_id = acting_user_id(request.user)
            if f"filters:{FilterTypes.RELEASES}" in options:
                if features.has("projects:custom-inbound-filters", project, actor=request.user):
                    set_list(
                        project,
                        FilterTypes.RELEASES,
                        clean_lines(
                            FilterTypes.RELEASES,
                            options[f"filters:{FilterTypes.RELEASES}"].split("\n"),
                        ),
                        updated_by_id=updated_by_id,
                    )
                else:
                    return Response({"detail": "You do not have that feature enabled"}, status=400)
            if f"filters:{FilterTypes.ERROR_MESSAGES}" in options:
                if features.has("projects:custom-inbound-filters", project, actor=request.user):
                    set_list(
                        project,
                        FilterTypes.ERROR_MESSAGES,
                        clean_lines(
                            FilterTypes.ERROR_MESSAGES,
                            options[f"filters:{FilterTypes.ERROR_MESSAGES}"].split("\n"),
                        ),
                        updated_by_id=updated_by_id,
                    )
                else:
                    return Response({"detail": "You do not have that feature enabled"}, status=400)
            if f"filters:{FilterTypes.LOG_MESSAGES}" in options:
                if features.has(
                    "projects:custom-inbound-filters", project, actor=request.user
                ) and features.has(
                    "organizations:ourlogs-ingestion", project.organization, actor=request.user
                ):
                    set_list(
                        project,
                        FilterTypes.LOG_MESSAGES,
                        clean_lines(
                            FilterTypes.LOG_MESSAGES,
                            options[f"filters:{FilterTypes.LOG_MESSAGES}"].split("\n"),
                        ),
                        updated_by_id=updated_by_id,
                    )
                else:
                    return Response({"detail": "You do not have that feature enabled"}, status=400)
            if f"filters:{FilterTypes.TRACE_METRIC_NAMES}" in options:
                if features.has(
                    "projects:custom-inbound-filters", project, actor=request.user
                ) and features.has(
                    "organizations:tracemetrics-ingestion", project.organization, actor=request.user
                ):
                    set_list(
                        project,
                        FilterTypes.TRACE_METRIC_NAMES,
                        clean_lines(
                            FilterTypes.TRACE_METRIC_NAMES,
                            options[f"filters:{FilterTypes.TRACE_METRIC_NAMES}"].split("\n"),
                        ),
                        updated_by_id=updated_by_id,
                    )
                else:
                    return Response({"detail": "You do not have that feature enabled"}, status=400)
            if "copy_from_project" in result:
                if not project.copy_settings_from(
                    result["copy_from_project"], updated_by_id=updated_by_id
                ):
                    return Response({"detail": "Copy project settings failed."}, status=409)

            if "sentry:dynamic_sampling_biases" in changed_proj_settings:
                self.dynamic_sampling_biases_audit_log(
                    project,
                    request,
                    old_data.get("dynamicSamplingBiases"),
                    result.get("dynamicSamplingBiases"),
                )
                if len(changed_proj_settings) == 1:
                    body_partial: _ProjectDetailsResponse = serialize(
                        project, request.user, DetailedProjectSerializer(), access=request.access
                    )
                    return Response(body_partial)

            if "sentry:uptime_autodetection" in options:
                project.update_option(
                    "sentry:uptime_autodetection", bool(options["sentry:uptime_autodetection"])
                )

        self.create_audit_entry(
            request=request,
            organization=project.organization,
            target_object=project.id,
            event=audit_log.get_event_id("PROJECT_EDIT"),
            data={**changed_proj_settings, **project.get_audit_log_data()},
        )

        body: _ProjectDetailsResponse = serialize(
            project, request.user, DetailedProjectSerializer(), access=request.access
        )
        if not has_dynamic_sampling(project.organization):
            body["dynamicSamplingBiases"] = None
        # If here because the case of when no dynamic sampling is enabled at all, you would want to kick
        # out both keys actually

        return Response(body)

    @extend_schema(
        operation_id="deleteProject",
        summary="Delete a Project",
        parameters=[GlobalParams.ORG_ID_OR_SLUG, GlobalParams.PROJECT_ID_OR_SLUG],
        responses={
            204: RESPONSE_NO_CONTENT,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
    )
    def delete(self, request: Request, project: Project) -> Response[None] | Response[str]:
        """
        Schedules a project for deletion.

        Deletion happens asynchronously and therefore is not immediate. However once deletion has
        begun the state of a project changes and will be hidden from most public views.
        """
        if project.is_internal_project():
            return Response(
                '{"error": "Cannot remove projects internally used by Sentry."}',
                status=status.HTTP_403_FORBIDDEN,
            )

        # In most cases we want to confirm password before deleting a project, but this isn't
        # necessary if we never received any events in the first place. This allows us to avoid
        # password confirmation in onboarding when undoing project creation.
        if project.first_event is not None:
            require_sudo(request)

        updated = Project.objects.filter(id=project.id, status=ObjectStatus.ACTIVE).update(
            status=ObjectStatus.PENDING_DELETION
        )
        if updated:
            scheduled = CellScheduledDeletion.schedule(project, days=0, actor=request.user)

            common_audit_data = {
                "organization": project.organization,
                "target_object": project.id,
            }

            if request.data.get("origin"):
                self.create_audit_entry(
                    transaction_id=scheduled.id,
                    **common_audit_data,
                    request=request,
                    event=audit_log.get_event_id("PROJECT_REMOVE_WITH_ORIGIN"),
                    data={
                        **project.get_audit_log_data(),
                        "origin": request.data.get("origin"),
                    },
                )
            else:
                self.create_audit_entry(
                    transaction_id=scheduled.id,
                    **common_audit_data,
                    request=request,
                    event=audit_log.get_event_id("PROJECT_REMOVE"),
                    data={**project.get_audit_log_data()},
                )

            project.rename_on_pending_deletion()

            # Tell seer to delete all the project's grouping records
            if project_uses_seer_similarity(project):
                call_seer_delete_project_grouping_records.apply_async(args=[project.id])

        return Response(status=204)

    def dynamic_sampling_biases_audit_log(
        self,
        project: Project,
        request: Request,
        old_raw_dynamic_sampling_biases: list[dict[str, object]] | None,
        new_raw_dynamic_sampling_biases: list[dict[str, object]],
    ) -> None:
        """
        Compares the previous and next dynamic sampling biases object, triggering audit logs according to the changes.
        We are currently verifying the following cases:

        Enabling
            We make a loop through the whole object, comparing next with previous biases.
            If we detect that the current bias is disabled and the updated same bias is enabled, this is triggered

        Disabling
            We make a loop through the whole object, comparing next with previous biases.
            If we detect that the current bias is enabled and the updated same bias is disabled, this is triggered


        :old_raw_dynamic_sampling_biases: The dynamic sampling biases object before the changes
        :new_raw_dynamic_sampling_biases: The updated dynamic sampling biases object
        """

        if old_raw_dynamic_sampling_biases is None:
            return

        old_biases = {bias["id"]: bias for bias in old_raw_dynamic_sampling_biases}
        new_biases = {bias["id"]: bias for bias in new_raw_dynamic_sampling_biases}
        for bias_id, new_bias in new_biases.items():
            old_bias = old_biases.get(bias_id)
            if (old_bias is None and new_bias["active"]) or (
                old_bias is not None and new_bias["active"] != old_bias["active"]
            ):
                self.create_audit_entry(
                    request=request,
                    organization=project.organization,
                    target_object=project.id,
                    event=audit_log.get_event_id(
                        "SAMPLING_BIAS_ENABLED" if new_bias["active"] else "SAMPLING_BIAS_DISABLED"
                    ),
                    data={**project.get_audit_log_data(), "name": bias_id},
                )
                return
