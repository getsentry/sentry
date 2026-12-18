import logging
from collections.abc import Iterable, Mapping, Sequence
from typing import Annotated, Any, Literal, NamedTuple, TypedDict, cast

import sentry_sdk
from django.utils.encoding import force_bytes, force_str
from drf_spectacular.utils import extend_schema
from packaging.version import Version
from rest_framework.exceptions import NotFound
from rest_framework.request import Request
from rest_framework.response import Response

from sentry import options
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.project import ProjectEndpoint
from sentry.apidocs.constants import RESPONSE_FORBIDDEN, RESPONSE_NOT_FOUND, RESPONSE_UNAUTHORIZED
from sentry.apidocs.descriptions import ApiDescription
from sentry.apidocs.examples.source_map_debug_examples import SourceMapDebugExamples
from sentry.apidocs.formats import Url, absolute_url
from sentry.apidocs.parameters import EventParams, GlobalParams
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.debug_files.release_files import maybe_renew_releasefiles
from sentry.eventstore.models import Event, GroupEvent
from sentry.models.artifactbundle import (
    ArtifactBundle,
    ArtifactBundleArchive,
    ArtifactBundleIndex,
    ProjectArtifactBundle,
    ReleaseArtifactBundle,
)
from sentry.models.project import Project
from sentry.models.release import Release
from sentry.models.releasefile import (
    ARTIFACT_INDEX_FILENAME,
    ARTIFACT_INDEX_TYPE,
    ReleaseArchive,
    ReleaseFile,
)
from sentry.sdk_updates import get_sdk_index
from sentry.services import eventstore
from sentry.utils import json, metrics
from sentry.utils.javascript import find_sourcemap
from sentry.utils.safe import get_path


def _sourcemap_header(headers: Mapping[str, object]) -> str | None:
    return cast("str | None", headers.get("sourcemap", headers.get("x-sourcemap")))


from sentry.utils.urls import non_standard_url_join

logger = logging.getLogger(__name__)

MIN_JS_SDK_VERSION_FOR_DEBUG_IDS = "7.56.0"
MIN_REACT_NATIVE_SDK_VERSION_FOR_DEBUG_IDS = "5.11.1"
MIN_ELECTRON_SDK_VERSION_FOR_DEBUG_IDS = "4.6.0"
MIN_NEXTJS_AND_SVELTEKIT_SDK_VERSION_FOR_DEBUG_IDS = "8.0.0"

NO_DEBUG_ID_SDKS = {
    "sentry.javascript.capacitor",
    "sentry.javascript.wasm",
    "sentry.javascript.cordova",
}

# This number will equate to an upper bound of file lookups/downloads
ARTIFACT_INDEX_LOOKUP_LIMIT = 25

# Upper bound on the number of bundles whose files `get_release_bundle_urls` reads.
URL_MATCH_MAX_BUNDLES = 1000


class ScrapingResultSuccess(TypedDict):
    url: Annotated[Url, ApiDescription("URL Sentry fetched")]
    status: Annotated[
        Literal["success"], ApiDescription("Result of fetching the file, always success")
    ]


class ScrapingResultNotAttempted(TypedDict):
    url: Annotated[Url, ApiDescription("URL Sentry didn't fetch")]
    status: Annotated[
        Literal["not_attempted"],
        ApiDescription("Result of fetching the file, always not_attempted"),
    ]


class ScrapingResultFailure(TypedDict):
    url: Annotated[Url, ApiDescription("URL Sentry failed to fetch")]
    status: Annotated[
        Literal["failure"], ApiDescription("Result of fetching the file, always failure")
    ]
    reason: Annotated[
        Literal[
            "not_found",
            "disabled",
            "invalid_host",
            "permission_denied",
            "timeout",
            "download_error",
            "other",
        ],
        ApiDescription(
            "Why fetching failed, such as not_found, disabled, invalid_host, permission_denied or timeout"
        ),
    ]
    details: Annotated[str | None, ApiDescription("More details about the failure")]


class SourceMapScrapingProcessResult(TypedDict):
    source_file: Annotated[
        None | (ScrapingResultSuccess | ScrapingResultNotAttempted | ScrapingResultFailure),
        ApiDescription(
            "Result of fetching the frame's source file from the web. Null when there's no data"
        ),
    ]
    source_map: Annotated[
        None | (ScrapingResultSuccess | ScrapingResultNotAttempted | ScrapingResultFailure),
        ApiDescription(
            "Result of fetching the frame's source map from the web. Null when there's no data"
        ),
    ]


class SourceMapDebugIdProcessResult(TypedDict):
    debug_id: Annotated[
        str | None,
        ApiDescription("Debug ID of the frame's source file. Null when the frame has none"),
    ]
    uploaded_source_file_with_correct_debug_id: Annotated[
        bool,
        ApiDescription(
            "Whether a source file with the frame's debug ID was found when the event was processed"
        ),
    ]
    uploaded_source_map_with_correct_debug_id: Annotated[
        bool,
        ApiDescription(
            "Whether a source map with the frame's debug ID was found when the event was processed"
        ),
    ]


class SourceMapReleaseProcessResult(TypedDict):
    abs_path: Annotated[str, ApiDescription("Absolute path of the frame's file")]
    matching_source_file_names: Annotated[
        list[str], ApiDescription("Uploaded file names that could match the frame's file")
    ]
    matching_source_map_name: Annotated[
        str | None, ApiDescription("Name of the uploaded source map that matches the frame's file")
    ]
    source_map_reference: Annotated[
        str | None,
        ApiDescription(
            "Source map the source file refers to, from its sourceMappingURL or SourceMap header"
        ),
    ]
    source_file_lookup_result: Annotated[
        Literal["found", "wrong-dist", "unsuccessful"],
        ApiDescription(
            "Result of looking up the source file in the release: found, wrong-dist or unsuccessful"
        ),
    ]
    source_map_lookup_result: Annotated[
        Literal["found", "wrong-dist", "unsuccessful"],
        ApiDescription(
            "Result of looking up the source map in the release: found, wrong-dist or unsuccessful"
        ),
    ]


class SourceMapDebugFrame(TypedDict):
    debug_id_process: Annotated[
        SourceMapDebugIdProcessResult,
        ApiDescription("Results of resolving the frame with debug IDs"),
    ]
    release_process: Annotated[
        SourceMapReleaseProcessResult | None,
        ApiDescription(
            "Results of resolving the frame with release artifacts. Null when the event has no release"
        ),
    ]
    scraping_process: Annotated[
        SourceMapScrapingProcessResult,
        ApiDescription("Results of fetching the frame's files from the web"),
    ]


class SourceMapDebugException(TypedDict):
    frames: Annotated[
        list[SourceMapDebugFrame],
        ApiDescription("Source map debug results for each frame of the exception"),
    ]


class SourceMapDebugResponse(TypedDict):
    dist: Annotated[str | None, ApiDescription("Distribution of the event")]
    release: Annotated[str | None, ApiDescription("Release of the event")]
    exceptions: Annotated[
        list[SourceMapDebugException],
        ApiDescription("Source map debug results for each exception in the event"),
    ]
    has_debug_ids: Annotated[bool, ApiDescription("Whether the event has debug IDs")]
    min_debug_id_sdk_version: Annotated[
        str | None,
        ApiDescription("Minimum SDK version that supports debug IDs. Null when there's none"),
    ]
    sdk_version: Annotated[str | None, ApiDescription("Version of the SDK that sent the event")]
    project_has_some_artifact_bundle: Annotated[
        bool, ApiDescription("Whether the project has any artifact bundles")
    ]
    release_has_some_artifact: Annotated[
        bool, ApiDescription("Whether the event's release has any uploaded artifacts")
    ]
    has_uploaded_some_artifact_with_a_debug_id: Annotated[
        bool, ApiDescription("Whether any artifact with a debug ID was uploaded for the project")
    ]
    sdk_debug_id_support: Annotated[
        Literal["not-supported", "unofficial-sdk", "needs-upgrade", "full"],
        ApiDescription(
            "Whether the event's SDK supports debug IDs: not-supported, unofficial-sdk, needs-upgrade or full"
        ),
    ]
    has_scraping_data: Annotated[
        bool, ApiDescription("Whether the event has data about fetching source files from the web")
    ]


@cell_silo_endpoint
@extend_schema(tags=["Events"])
class SourceMapDebugEndpoint(ProjectEndpoint):
    publish_status = {
        "GET": ApiPublishStatus.PUBLIC,
    }

    owner = ApiOwner.WEB_FRONTEND_SDKS

    @extend_schema(
        operation_id="getProjectEventSourceMapDebug",
        summary="Get Debug Information Related to Source Maps for a Given Event",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            GlobalParams.PROJECT_ID_OR_SLUG,
            EventParams.EVENT_ID,
        ],
        request=None,
        responses={
            200: inline_sentry_response_serializer("SourceMapDebug", SourceMapDebugResponse),
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=SourceMapDebugExamples.GET_SOURCE_MAP_DEBUG,
    )
    def get(
        self, request: Request, project: Project, event_id: str
    ) -> Response[SourceMapDebugResponse]:
        """
        Return a list of source map errors for a given event.
        """

        event = eventstore.backend.get_event_by_id(project.id, event_id)
        if event is None:
            raise NotFound(detail="Event not found")

        sentry_sdk.set_attribute("event.type", event.get_event_type())

        event_data = event.data

        release = None
        if event.release is not None:
            try:
                release = Release.objects.get(
                    organization=project.organization, version=event.release
                )
            except Release.DoesNotExist:
                pass

        # get general information about what has been uploaded
        project_has_some_artifact_bundle = ArtifactBundle.objects.filter(
            projectartifactbundle__project_id=project.id,
        ).exists()
        has_uploaded_release_bundle_with_release = False
        has_uploaded_artifact_bundle_with_release = False
        if release is not None:
            has_uploaded_release_bundle_with_release = ReleaseFile.objects.filter(
                release_id=release.id
            ).exists()
            has_uploaded_artifact_bundle_with_release = ReleaseArtifactBundle.objects.filter(
                organization_id=project.organization_id, release_name=release.version
            ).exists()
        debug_images = get_path(event_data, "debug_meta", "images")
        debug_images = debug_images if debug_images is not None else []

        # Get all abs paths and query for their existence so that we can match release artifacts
        release_process_abs_path_data = {}
        if release is not None:
            abs_paths = get_abs_paths_in_event(event_data)
            # Read once for all the frames.
            release_bundle_urls = get_release_bundle_urls(project, release) if abs_paths else None
            # Release files are shared by all abs paths, so look them up once instead of per path.
            release_file_cache = ReleaseFileLookupCache(project, release, event.dist)
            release_file_cache.prefetch_basic_files(
                name for abs_path in abs_paths for name in ReleaseFile.normalize(abs_path)
            )
            for abs_path in abs_paths:
                path_data = ReleaseLookupData(
                    abs_path,
                    project,
                    release,
                    event,
                    release_bundle_urls.urls if release_bundle_urls is not None else None,
                    release_file_cache,
                ).to_dict()
                release_process_abs_path_data[abs_path] = path_data
            if release_bundle_urls is not None:
                report_unsuccessful_url_matches(
                    project, release, release_bundle_urls, release_process_abs_path_data.values()
                )

        # Get a map that maps from abs_path to scraping data
        scraping_attempt_map = get_scraping_attempt_map(event_data)

        # build information about individual exceptions and their stack traces
        processed_exceptions: list[SourceMapDebugException] = []
        exception_values = get_path(event_data, "exception", "values")
        if exception_values is not None:
            for exception_value in exception_values:
                processed_frames: list[SourceMapDebugFrame] = []
                frames = get_path(exception_value, "raw_stacktrace", "frames")
                stacktrace_frames = get_path(exception_value, "stacktrace", "frames")
                if frames is not None:
                    for frame_index, frame in enumerate(frames):
                        abs_path = get_path(frame, "abs_path")
                        debug_id = next(
                            (
                                debug_image["debug_id"]
                                for debug_image in debug_images
                                if debug_image["type"] == "sourcemap"
                                and abs_path == debug_image["code_file"]
                            ),
                            None,
                        )
                        processed_frames.append(
                            {
                                "debug_id_process": get_debug_id_data_for_frame(
                                    debug_id, frame_index, stacktrace_frames
                                ),
                                "release_process": release_process_abs_path_data.get(abs_path),
                                "scraping_process": get_scraping_data_for_frame(
                                    scraping_attempt_map, frame, frame_index, stacktrace_frames
                                ),
                            }
                        )
                processed_exceptions.append({"frames": processed_frames})

        has_uploaded_some_artifact_with_a_debug_id = any(
            frame["debug_id_process"]["uploaded_source_file_with_correct_debug_id"]
            or frame["debug_id_process"]["uploaded_source_map_with_correct_debug_id"]
            for exception in processed_exceptions
            for frame in exception["frames"]
        ) or project_has_some_artifact_with_a_debug_id(project)

        sdk_debug_id_support, min_debug_id_sdk_version = get_sdk_debug_id_support(event_data)

        return Response(
            {
                "dist": event.dist,
                "release": event.release,
                "exceptions": processed_exceptions,
                "has_debug_ids": event_has_debug_ids(event_data),
                "sdk_version": get_path(event_data, "sdk", "version"),
                "project_has_some_artifact_bundle": project_has_some_artifact_bundle,
                "release_has_some_artifact": has_uploaded_release_bundle_with_release
                or has_uploaded_artifact_bundle_with_release,
                "has_uploaded_some_artifact_with_a_debug_id": has_uploaded_some_artifact_with_a_debug_id,
                "sdk_debug_id_support": sdk_debug_id_support,
                "min_debug_id_sdk_version": min_debug_id_sdk_version,
                "has_scraping_data": event_data.get("scraping_attempts") is not None,
            }
        )


def get_debug_id_data_for_frame(
    debug_id: str | None,
    raw_frame_index: int,
    stacktrace_frames: Sequence[Any] | None,
) -> SourceMapDebugIdProcessResult:
    frame_data = get_path(stacktrace_frames, raw_frame_index, "data", default={})

    # Events processed by an older Symbolicator have no lookup results, so both stay False.
    # This fallback can go once those events are past the 90 day retention.
    return {
        "debug_id": debug_id,
        "uploaded_source_file_with_correct_debug_id": debug_id is not None
        and frame_data.get("minified_source_found_by_debug_id") is True,
        "uploaded_source_map_with_correct_debug_id": debug_id is not None
        and frame_data.get("sourcemap_found_by_debug_id") is True,
    }


def get_scraping_data_for_frame(
    scraping_attempt_map: Mapping[str, Any],
    raw_frame: Mapping[str, Any],
    raw_frame_index: int,
    stacktrace_frames: Sequence[Any] | None,
) -> SourceMapScrapingProcessResult:
    scraping_data: SourceMapScrapingProcessResult = {"source_file": None, "source_map": None}

    abs_path = get_path(raw_frame, "abs_path")
    if abs_path is None:
        return scraping_data

    scraping_data["source_file"] = scraping_attempt_map.get(abs_path)

    frame = None
    if stacktrace_frames is not None:
        try:
            frame = stacktrace_frames[raw_frame_index]
        except IndexError:
            pass

    source_map_url = get_path(frame, "data", "sourcemap")
    if source_map_url is not None:
        scraping_data["source_map"] = scraping_attempt_map.get(source_map_url)

    return scraping_data


class ReleaseFileLookupCache:
    """
    The `ReleaseFile` lookups of a release, shared by the `ReleaseLookupData` of every abs path
    in an event so that each query runs once per request rather than once per abs path.
    """

    def __init__(self, project: Project, release: Release, dist: str | None) -> None:
        self.project = project
        self.release = release
        self.dist = dist
        # Un-zipped release files by name. A name maps to an empty list once it was looked up.
        self._basic_files_by_name: dict[str, list[ReleaseFile]] = {}
        self._artifact_index_release_files: list[ReleaseFile] | None = None
        self._dist_matched_artifact_index_release_file: ReleaseFile | None = None
        self._dist_matched_artifact_index_loaded = False
        # The "files" of artifact indexes, by `ReleaseFile` id.
        self._artifact_index_files: dict[int, Any] = {}
        # Release bundles by ident.
        self._release_bundles: dict[str, ReleaseFile] = {}

    def prefetch_basic_files(self, names: Iterable[str]) -> None:
        missing = set(names).difference(self._basic_files_by_name)
        if not missing:
            return

        release_files = list(
            ReleaseFile.objects.filter(
                organization_id=self.project.organization_id,
                release_id=self.release.id,
                name__in=missing,
                artifact_count=1,  # Filter for un-zipped files
            ).select_related("file")
        )
        maybe_renew_releasefiles(release_files)

        for name in missing:
            self._basic_files_by_name[name] = []
        for release_file in release_files:
            self._basic_files_by_name[release_file.name].append(release_file)

    def get_basic_files(self, names: Sequence[str]) -> list[ReleaseFile]:
        self.prefetch_basic_files(names)
        return [
            release_file
            for name in dict.fromkeys(names)
            for release_file in self._basic_files_by_name[name]
        ]

    def get_artifact_index_release_files(self) -> list[ReleaseFile]:
        if self._artifact_index_release_files is not None:
            return self._artifact_index_release_files

        self._artifact_index_release_files = list(
            ReleaseFile.objects.filter(
                organization_id=self.project.organization_id,
                release_id=self.release.id,
                file__type="release.artifact-index",
            ).select_related("file")[:ARTIFACT_INDEX_LOOKUP_LIMIT]
        )  # limit by something sane in case people have a large number of dists for the same release
        maybe_renew_releasefiles(self._artifact_index_release_files)

        return self._artifact_index_release_files

    def get_dist_matched_artifact_index_release_file(self) -> ReleaseFile | None:
        if self._dist_matched_artifact_index_loaded:
            return self._dist_matched_artifact_index_release_file

        self._dist_matched_artifact_index_release_file = (
            ReleaseFile.objects.filter(
                organization_id=self.project.organization_id,
                release_id=self.release.id,
                ident=ReleaseFile.get_ident(ARTIFACT_INDEX_FILENAME, self.dist),
                file__type=ARTIFACT_INDEX_TYPE,
            )
            .select_related("file")
            .get_or_none()
        )
        self._dist_matched_artifact_index_loaded = True
        if self._dist_matched_artifact_index_release_file:
            maybe_renew_releasefiles([self._dist_matched_artifact_index_release_file])

        return self._dist_matched_artifact_index_release_file

    def get_artifact_index_files(self, artifact_index_file: ReleaseFile) -> Any:
        if artifact_index_file.id not in self._artifact_index_files:
            raw_data = json.load(artifact_index_file.file.getfile())
            self._artifact_index_files[artifact_index_file.id] = raw_data.get("files")
        return self._artifact_index_files[artifact_index_file.id]

    def get_release_bundle(self, archive_ident: str) -> ReleaseFile:
        if archive_ident not in self._release_bundles:
            archive_file = ReleaseFile.objects.select_related("file").get(
                organization_id=self.project.organization_id,
                release_id=self.release.id,
                file__type="release.bundle",
                ident=archive_ident,
            )
            maybe_renew_releasefiles([archive_file])
            self._release_bundles[archive_ident] = archive_file
        return self._release_bundles[archive_ident]


class ReleaseLookupData:
    def __init__(
        self,
        abs_path: str,
        project: Project,
        release: Release,
        event: Event | GroupEvent,
        release_bundle_urls: Mapping[str, set[int]] | None = None,
        release_file_cache: ReleaseFileLookupCache | None = None,
    ) -> None:
        self.abs_path = abs_path
        self.project = project
        self.release = release
        self.event = event
        # See `get_release_bundle_urls`.
        self.release_bundle_urls = release_bundle_urls
        # See `ReleaseFileLookupCache`.
        self.release_file_cache = (
            release_file_cache
            if release_file_cache is not None
            else ReleaseFileLookupCache(project, release, event.dist)
        )

        self.matching_source_file_names = ReleaseFile.normalize(abs_path)

        # Source file lookup result variables
        self.source_file_lookup_result: Literal["found", "wrong-dist", "unsuccessful"] = (
            "unsuccessful"
        )
        # The name of the source file artifact that was found, e.g. "~/static/bundle.min.js"
        self.found_source_file_name: str | None = None
        # The source map reference as found in the source file or its headers, e.g. "https://example.com/static/bundle.min.js.map"
        self.source_map_reference: str | None = None
        # The location where Sentry will look for the source map (relative to the source file), e.g. "bundle.min.js.map"
        self.matching_source_map_name: str | None = None

        self._find_source_file_in_basic_uploaded_files()
        self._find_source_file_in_artifact_indexes()
        self._find_source_file_in_artifact_bundles()

        # Source map lookup result variable
        self.source_map_lookup_result: Literal["found", "wrong-dist", "unsuccessful"] = (
            "unsuccessful"
        )

        if self.source_map_reference is not None and self.found_source_file_name is not None:  # type: ignore[unreachable]
            if self.source_map_reference.startswith("data:"):  # type: ignore[unreachable]
                self.source_map_reference = "Inline Sourcemap"
                self.source_map_lookup_result = "found"
            else:
                matching_source_map_name = get_matching_source_map_location(
                    self.found_source_file_name, self.source_map_reference
                )
                self.matching_source_map_name = matching_source_map_name
                self._find_source_map_in_basic_uploaded_files(matching_source_map_name)
                self._find_source_map_in_artifact_indexes(matching_source_map_name)
                self._find_source_map_in_artifact_bundles(matching_source_map_name)

    def to_dict(self) -> SourceMapReleaseProcessResult:
        return {
            "abs_path": self.abs_path,
            "matching_source_file_names": self.matching_source_file_names,
            "matching_source_map_name": self.matching_source_map_name,
            "source_map_reference": self.source_map_reference,
            "source_file_lookup_result": self.source_file_lookup_result,
            "source_map_lookup_result": self.source_map_lookup_result,
        }

    def _find_source_file_in_basic_uploaded_files(self) -> None:
        if self.source_file_lookup_result == "found":
            return

        basic_release_source_files = self.release_file_cache.get_basic_files(
            self.matching_source_file_names
        )

        if len(basic_release_source_files) > 0:
            self.source_file_lookup_result = "wrong-dist"

        for possible_release_file in basic_release_source_files:
            # Chck if dist matches
            if possible_release_file.ident == ReleaseFile.get_ident(
                possible_release_file.name, self.event.dist
            ):
                self.source_file_lookup_result = "found"
                self.found_source_file_name = possible_release_file.name
                sourcemap_bytes: bytes | None = None
                if possible_release_file.file.headers:
                    headers = ArtifactBundleArchive.normalize_headers(
                        possible_release_file.file.headers
                    )
                    sourcemap_header = _sourcemap_header(headers)
                    sourcemap_bytes = (
                        force_bytes(sourcemap_header) if sourcemap_header is not None else None
                    )
                try:
                    source_map_reference = find_sourcemap(
                        sourcemap_bytes, possible_release_file.file.getfile().read()
                    )
                    self.source_map_reference = (
                        force_str(source_map_reference)
                        if source_map_reference is not None
                        else None
                    )
                except AssertionError:
                    pass
                return

    def _find_source_file_in_artifact_indexes(self) -> None:
        if self.source_file_lookup_result == "found":
            return

        dist_matched_artifact_index_release_file = (
            self.release_file_cache.get_dist_matched_artifact_index_release_file()
        )
        if dist_matched_artifact_index_release_file is not None:
            files = self.release_file_cache.get_artifact_index_files(
                dist_matched_artifact_index_release_file
            )
            for potential_source_file_name in self.matching_source_file_names:
                matching_file = files.get(potential_source_file_name)
                if matching_file is not None:
                    self.found_source_file_name = potential_source_file_name
                    self.source_file_lookup_result = "found"
                    archive_ident = matching_file.get("archive_ident")
                    if archive_ident is not None:
                        archive_file = self.release_file_cache.get_release_bundle(archive_ident)
                        with ReleaseArchive(archive_file.file.getfile()) as archive:
                            source_file, headers = archive.get_file_by_url(
                                self.found_source_file_name
                            )
                            headers = ArtifactBundleArchive.normalize_headers(headers)
                            sourcemap_header = _sourcemap_header(headers)
                            sourcemap_bytes = (
                                force_bytes(sourcemap_header)
                                if sourcemap_header is not None
                                else None
                            )
                            source_map_reference = find_sourcemap(
                                sourcemap_bytes, source_file.read()
                            )
                            self.source_map_reference = (
                                force_str(source_map_reference)
                                if source_map_reference is not None
                                else None
                            )
                    return

        for artifact_index_file in self.release_file_cache.get_artifact_index_release_files():
            files = self.release_file_cache.get_artifact_index_files(artifact_index_file)
            for potential_source_file_name in self.matching_source_file_names:
                if files.get(potential_source_file_name) is not None:
                    self.source_file_lookup_result = "wrong-dist"
                    return

    def _find_source_file_in_artifact_bundles(self) -> None:
        if self.source_file_lookup_result == "found":
            return

        possible_release_artifact_bundles = self._get_release_artifact_bundles_with_url(
            self.matching_source_file_names
        )
        if len(possible_release_artifact_bundles) > 0:
            self.source_file_lookup_result = "wrong-dist"
        for possible_release_artifact_bundle in possible_release_artifact_bundles:
            if possible_release_artifact_bundle.dist_name == (self.event.dist or ""):
                with ArtifactBundleArchive(
                    possible_release_artifact_bundle.artifact_bundle.get_file()
                ) as archive:
                    archive_urls = archive.get_all_urls()
                    for potential_source_file_name in self.matching_source_file_names:
                        if potential_source_file_name in archive_urls:
                            matching_file, headers = archive.get_file_by_url(
                                potential_source_file_name
                            )
                            with matching_file:
                                headers = ArtifactBundleArchive.normalize_headers(headers)
                                self.source_file_lookup_result = "found"
                                self.found_source_file_name = potential_source_file_name
                                sourcemap_header = _sourcemap_header(headers)
                                sourcemap_bytes = (
                                    force_bytes(sourcemap_header)
                                    if sourcemap_header is not None
                                    else None
                                )
                                try:
                                    source_map_reference = find_sourcemap(
                                        sourcemap_bytes, matching_file.read()
                                    )
                                    self.source_map_reference = (
                                        force_str(source_map_reference)
                                        if source_map_reference is not None
                                        else None
                                    )
                                except Exception:
                                    pass
                            return

    def _find_source_map_in_basic_uploaded_files(self, matching_source_map_name: str) -> None:
        if self.source_map_lookup_result == "found":
            return

        basic_release_source_map_files = self.release_file_cache.get_basic_files(
            [matching_source_map_name]
        )

        if len(basic_release_source_map_files) > 0:
            self.source_map_lookup_result = "wrong-dist"
        for basic_release_source_map_file in basic_release_source_map_files:
            if basic_release_source_map_file.ident == ReleaseFile.get_ident(
                basic_release_source_map_file.name, self.event.dist
            ):
                self.source_map_lookup_result = "found"
                return

    def _find_source_map_in_artifact_indexes(self, matching_source_map_name: str) -> None:
        if self.source_map_lookup_result == "found":
            return

        dist_matched_artifact_index_release_file = (
            self.release_file_cache.get_dist_matched_artifact_index_release_file()
        )
        if dist_matched_artifact_index_release_file is not None:
            files = self.release_file_cache.get_artifact_index_files(
                dist_matched_artifact_index_release_file
            )
            if files.get(matching_source_map_name) is not None:
                self.source_map_lookup_result = "found"
                return

        for artifact_index_file in self.release_file_cache.get_artifact_index_release_files():
            files = self.release_file_cache.get_artifact_index_files(artifact_index_file)
            if files.get(matching_source_map_name) is not None:
                self.source_map_lookup_result = "wrong-dist"
                return

    def _find_source_map_in_artifact_bundles(self, matching_source_map_name: str) -> None:
        if self.source_map_lookup_result == "found":
            return

        possible_release_artifact_bundles = self._get_release_artifact_bundles_with_url(
            [matching_source_map_name]
        )
        if len(possible_release_artifact_bundles) > 0:
            self.source_map_lookup_result = "wrong-dist"
        for possible_release_artifact_bundle in possible_release_artifact_bundles:
            if possible_release_artifact_bundle.dist_name == (self.event.dist or ""):
                self.source_map_lookup_result = "found"
                return

    def _get_release_artifact_bundles_with_url(
        self, urls: list[str]
    ) -> list[ReleaseArtifactBundle]:
        """
        Returns the links of the release's bundles, of any dist, that contain a file at one of
        the `urls`.
        """
        if self.release_bundle_urls is None:
            return list(
                ReleaseArtifactBundle.objects.filter(
                    organization_id=self.project.organization.id,
                    release_name=self.release.version,
                    artifact_bundle__projectartifactbundle__project_id=self.project.id,
                    artifact_bundle__artifactbundleindex__organization_id=self.project.organization.id,
                    artifact_bundle__artifactbundleindex__url__in=urls,
                )
            )

        bundle_ids = {
            bundle_id for url in urls for bundle_id in self.release_bundle_urls.get(url, ())
        }
        return list(
            ReleaseArtifactBundle.objects.filter(
                organization_id=self.project.organization_id,
                release_name=self.release.version,
                artifact_bundle_id__in=bundle_ids,
            ).order_by("-artifact_bundle_id")
        )


class ReleaseBundleUrls(NamedTuple):
    # The URLs of the files read, each mapped to the ids of the bundles that contain it.
    urls: dict[str, set[int]]
    # Why bundles or files may have been left out, `index_rows` or `max_bundles`, or `None`.
    truncated_by: str | None
    # Whether the project's own newest bundles were read as well.
    project_fallback: bool


def get_release_bundle_urls(project: Project, release: Release) -> ReleaseBundleUrls | None:
    """
    Returns the URLs of the files in the release's newest bundles linked to the project, of any
    dist, each mapped to the ids of the bundles that contain it, and why bundles or files may have
    been left out. Returns `None` to look up each URL in all the release's bundles instead.

    Looking up a URL in all the release's bundles has no index on `url` to use, since the
    `(url, artifact_bundle_id)` index of `ArtifactBundleIndex` was dropped. With
    `sourcemaps.source-map-debug.url-match-max-index-rows` set, the `ArtifactBundleIndex` rows of
    the newest bundles are read by bundle instead, newest first, as long as the bundles' files add
    up to at most that many rows. The newest bundle is always read,
    up to that many rows if it alone has more files. Files only found in older bundles, or beyond
    the rows read, are reported as not found.

    The bundles are picked from the release's newest `URL_MATCH_MAX_BUNDLES` bundles of any
    project. If the project's bundles among those leave room in the budget, its bundles in the
    release are also picked from its own newest `URL_MATCH_MAX_BUNDLES` bundles. Only a project
    whose bundles in the release are older than both has none picked.
    """
    max_index_rows = options.get("sourcemaps.source-map-debug.url-match-max-index-rows")
    if max_index_rows <= 0:
        return None

    # The `(organization_id, release_name, dist_name, artifact_bundle_id)` index isn't ordered by
    # bundle across dists, so Postgres reads all of the release's links to find the newest. That's
    # cheap on its own, but joining every link to its project link and bundle takes seconds on
    # releases with tens of thousands of bundles, so only the newest links are joined below.
    release_bundle_ids = list(
        ReleaseArtifactBundle.objects.filter(
            organization_id=project.organization_id,
            release_name=release.version,
        )
        .order_by("-artifact_bundle_id")
        .values_list("artifact_bundle_id", flat=True)[:URL_MATCH_MAX_BUNDLES]
    )
    newest_bundles = list(
        ProjectArtifactBundle.objects.filter(
            project_id=project.id, artifact_bundle_id__in=release_bundle_ids
        )
        .values_list("artifact_bundle_id", "artifact_bundle__artifact_count")
        .order_by("-artifact_bundle_id")
    )
    # Older bundles can only be left out once the release has `URL_MATCH_MAX_BUNDLES` links.
    may_skip_older_bundles = len(release_bundle_ids) == URL_MATCH_MAX_BUNDLES
    used_project_fallback = False
    if may_skip_older_bundles and sum(dict(newest_bundles).values()) < max_index_rows:
        # A project that shares the release with others can have all of its bundles there older
        # than the release's newest links. Its own newest bundles come from the
        # `(project_id, artifact_bundle_id)` index, and only those are checked against the release.
        used_project_fallback = True
        project_bundle_ids = list(
            ProjectArtifactBundle.objects.filter(project_id=project.id)
            .order_by("-artifact_bundle_id")
            .values_list("artifact_bundle_id", flat=True)[:URL_MATCH_MAX_BUNDLES]
        )
        older_bundle_ids = set(
            ReleaseArtifactBundle.objects.filter(
                organization_id=project.organization_id,
                release_name=release.version,
                artifact_bundle_id__in=project_bundle_ids,
            ).values_list("artifact_bundle_id", flat=True)
        ).difference(bundle_id for bundle_id, _ in newest_bundles)
        # These are all older than the bundles above, so the list stays newest first.
        newest_bundles.extend(
            ArtifactBundle.objects.filter(id__in=older_bundle_ids)
            .order_by("-id")
            .values_list("id", "artifact_count")
        )
        may_skip_older_bundles = len(project_bundle_ids) == URL_MATCH_MAX_BUNDLES

    # Using a dict to keep the order and drop bundles repeated by links to several dists.
    bundle_ids: dict[int, None] = {}
    index_rows = 0
    truncated_by: str | None = None
    for bundle_id, artifact_count in newest_bundles:
        if bundle_id in bundle_ids:
            continue
        if bundle_ids and index_rows + artifact_count > max_index_rows:
            truncated_by = "index_rows"
            break
        bundle_ids[bundle_id] = None
        index_rows += artifact_count

    # The bundles all belong to the project's organization, and filtering on it as well could make
    # Postgres also read the organization's slice of the organization index. The limit holds the
    # rows read to the budget even when the newest bundle alone has more files.
    rows = list(
        ArtifactBundleIndex.objects.filter(artifact_bundle_id__in=list(bundle_ids))
        .order_by("-artifact_bundle_id")
        .values_list("artifact_bundle_id", "url")[: max_index_rows + 1]
    )
    if len(rows) > max_index_rows:
        del rows[max_index_rows:]
        truncated_by = "index_rows"
    if truncated_by is None and may_skip_older_bundles:
        # The project may have older bundles in the release that weren't considered.
        truncated_by = "max_bundles"

    metrics.distribution("source_map_debug.url_match.index_rows", len(rows))
    metrics.incr(
        "source_map_debug.url_match",
        tags={
            "truncated": truncated_by or "false",
            "project_fallback": str(used_project_fallback).lower(),
        },
    )
    # Files left out are reported as not found. The metric can't say for which releases, and the
    # endpoint gets few enough requests to log each truncated one.
    if truncated_by is not None:
        logger.info(
            "source_map_debug.url_match.truncated",
            extra={
                "organization_id": project.organization_id,
                "project_id": project.id,
                "release": release.version,
                "truncated_by": truncated_by,
                "project_fallback": used_project_fallback,
                "max_index_rows": max_index_rows,
                "bundles": len(bundle_ids),
                "index_rows": len(rows),
            },
        )

    release_bundle_urls: dict[str, set[int]] = {}
    for bundle_id, url in rows:
        release_bundle_urls.setdefault(url, set()).add(bundle_id)
    return ReleaseBundleUrls(release_bundle_urls, truncated_by, used_project_fallback)


def report_unsuccessful_url_matches(
    project: Project,
    release: Release,
    release_bundle_urls: ReleaseBundleUrls,
    results: Iterable[SourceMapReleaseProcessResult],
) -> None:
    """
    Counts the requests where a frame's file, or the source map of a file that was found, wasn't
    found, by whether the release's bundles were read in full. When they weren't, the file may be
    in a bundle that was left out, so each such request is logged with its organization, project
    and release.
    """
    paths = 0
    unsuccessful_files = 0
    unsuccessful_source_maps = 0
    for result in results:
        paths += 1
        if result["source_file_lookup_result"] == "unsuccessful":
            unsuccessful_files += 1
        elif (
            result["matching_source_map_name"] is not None
            and result["source_map_lookup_result"] == "unsuccessful"
        ):
            unsuccessful_source_maps += 1
    if not unsuccessful_files and not unsuccessful_source_maps:
        return

    truncated_by = release_bundle_urls.truncated_by
    metrics.incr(
        "source_map_debug.url_match.unsuccessful", tags={"truncated": truncated_by or "false"}
    )
    if truncated_by is not None:
        logger.info(
            "source_map_debug.url_match.unsuccessful_after_truncation",
            extra={
                "organization_id": project.organization_id,
                "project_id": project.id,
                "release": release.version,
                "truncated_by": truncated_by,
                "project_fallback": release_bundle_urls.project_fallback,
                "paths": paths,
                "unsuccessful_files": unsuccessful_files,
                "unsuccessful_source_maps": unsuccessful_source_maps,
            },
        )


def get_matching_source_map_location(source_file_path: str, source_map_reference: str) -> str:
    return non_standard_url_join(force_str(source_file_path), force_str(source_map_reference))


def event_has_debug_ids(event_data: Mapping[str, Any]) -> bool:
    debug_images = get_path(event_data, "debug_meta", "images")
    if debug_images is None:
        return False
    else:
        for debug_image in debug_images:
            if debug_image["type"] == "sourcemap":
                return True
        return False


def project_has_some_artifact_with_a_debug_id(project: Project) -> bool:
    """
    Whether any artifact bundle of the project contains a file with a debug ID.
    """
    # One lookup in the partial index of flagged links, which finds nothing for a project without any.
    return ProjectArtifactBundle.objects.filter(project_id=project.id, has_debug_ids=True).exists()


def get_sdk_debug_id_support(
    event_data: Mapping[str, Any],
) -> tuple[Literal["not-supported", "unofficial-sdk", "needs-upgrade", "full"], str | None]:
    sdk_name = get_path(event_data, "sdk", "name")

    official_sdks = None
    try:
        sdk_release_registry = get_sdk_index()
        official_sdks = [
            sdk for sdk in sdk_release_registry.keys() if sdk.startswith("sentry.javascript.")
        ]
    except Exception as e:
        sentry_sdk.capture_exception(e)

    if official_sdks is None or len(official_sdks) == 0:
        # Fallback list if release registry is not available
        official_sdks = [
            "sentry.javascript.angular",
            "sentry.javascript.angular-ivy",
            "sentry.javascript.astro",
            "sentry.javascript.browser",
            "sentry.javascript.capacitor",
            "sentry.javascript.cordova",
            "sentry.javascript.cloudflare",
            "sentry.javascript.electron",
            "sentry.javascript.gatsby",
            "sentry.javascript.nextjs",
            "sentry.javascript.node",
            "sentry.javascript.opentelemetry-node",
            "sentry.javascript.react",
            "sentry.javascript.react-native",
            "sentry.javascript.remix",
            "sentry.javascript.solid",
            "sentry.javascript.svelte",
            "sentry.javascript.sveltekit",
            "sentry.javascript.vue",
            "sentry.javascript.serverless",
        ]

    if sdk_name not in official_sdks or sdk_name is None:
        return "unofficial-sdk", None

    if sdk_name in NO_DEBUG_ID_SDKS:
        return "not-supported", None

    sdk_version = get_path(event_data, "sdk", "version")
    if sdk_version is None:
        return "unofficial-sdk", None

    if sdk_name == "sentry.javascript.react-native":
        return (
            (
                "full"
                if Version(sdk_version) >= Version(MIN_REACT_NATIVE_SDK_VERSION_FOR_DEBUG_IDS)
                else "needs-upgrade"
            ),
            MIN_REACT_NATIVE_SDK_VERSION_FOR_DEBUG_IDS,
        )

    if sdk_name == "sentry.javascript.electron":
        return (
            (
                "full"
                if Version(sdk_version) >= Version(MIN_ELECTRON_SDK_VERSION_FOR_DEBUG_IDS)
                else "needs-upgrade"
            ),
            MIN_ELECTRON_SDK_VERSION_FOR_DEBUG_IDS,
        )

    if sdk_name == "sentry.javascript.nextjs" or sdk_name == "sentry.javascript.sveltekit":
        return (
            (
                "full"
                if Version(sdk_version)
                >= Version(MIN_NEXTJS_AND_SVELTEKIT_SDK_VERSION_FOR_DEBUG_IDS)
                else "needs-upgrade"
            ),
            MIN_NEXTJS_AND_SVELTEKIT_SDK_VERSION_FOR_DEBUG_IDS,
        )

    return (
        (
            "full"
            if Version(sdk_version) >= Version(MIN_JS_SDK_VERSION_FOR_DEBUG_IDS)
            else "needs-upgrade"
        ),
        MIN_JS_SDK_VERSION_FOR_DEBUG_IDS,
    )


def get_abs_paths_in_event(event_data: Mapping[str, Any]) -> set[str]:
    abs_paths: set[str] = set()
    exception_values = get_path(event_data, "exception", "values")
    if exception_values is not None:
        for exception_value in exception_values:
            frames = get_path(exception_value, "raw_stacktrace", "frames")
            if frames is not None:
                for frame in frames:
                    abs_path = get_path(frame, "abs_path")
                    if abs_path:
                        abs_paths.add(abs_path)
    return abs_paths


def get_scraping_attempt_map(event_data: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    scraping_attempt_map: dict[str, dict[str, Any]] = {}  # maps from url to attempt
    scraping_attempts = event_data.get("scraping_attempts") or []
    for scraping_attempt in scraping_attempts:
        attempt_data = {
            "status": scraping_attempt["status"],
            "url": absolute_url(scraping_attempt["url"]),
        }

        reason = scraping_attempt.get("reason")
        if reason is not None:
            attempt_data["reason"] = reason

        details = scraping_attempt.get("details")
        if details is not None:
            attempt_data["details"] = details

        scraping_attempt_map[scraping_attempt["url"]] = attempt_data
    return scraping_attempt_map
