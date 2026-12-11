import functools
import os
from dataclasses import dataclass
from typing import TYPE_CHECKING, TypedDict

import meteorjson as orjson
from django.conf import settings
from packaging.version import InvalidVersion, Version

import sentry
from sentry.utils import metrics

if TYPE_CHECKING:
    from sentry.models.project import Project
    from sentry.models.projectkey import ProjectKey

LOADER_FOLDER = os.path.abspath(os.path.join(os.path.dirname(sentry.__file__), "loader"))


@dataclass(frozen=True)
class BrowserSdkRelease:
    version: Version
    # File names of the bundles the release publishes on the CDN. Empty when unknown.
    bundles: frozenset[str] = frozenset()


class _ManifestEntry(TypedDict):
    version: str
    bundles: list[str]


@functools.cache
def _load_bundle_manifest() -> dict[str, _ManifestEntry]:
    """Reads the file that `sentry.build._js_sdk_registry` writes at build time. It maps
    each SDK major to its newest stable release."""
    try:
        with open(os.path.join(LOADER_FOLDER, "_bundles.json"), "rb") as f:
            return orjson.loads(f.read())
    except OSError:
        return {}


def get_all_browser_sdk_version_versions() -> list[str]:
    return ["latest", "11.x", "10.x", "9.x", "8.x", "7.x", "6.x", "5.x", "4.x"]


def get_all_browser_sdk_version_choices() -> tuple[tuple[str, str], ...]:
    versions = get_all_browser_sdk_version_versions()

    rv = []
    for version in versions:
        rv.append((version, version))
    return tuple(rv)


def get_browser_sdk_version_choices(project: "Project") -> tuple[tuple[str, str], ...]:
    versions = get_available_sdk_versions_for_project(project)

    rv = []
    for version in versions:
        rv.append((version, version))
    return tuple(rv)


def get_browser_sdk_release(project_key: "ProjectKey") -> BrowserSdkRelease | None:
    """Returns the SDK release that the loader serves for this key, or None if there is none"""
    selected_version = get_selected_browser_sdk_version(project_key)
    # "latest" was phased out before the v8 release of the JS SDK, so it stays on v7.
    major = "7" if selected_version == "latest" else selected_version.split(".")[0]

    entry = _load_bundle_manifest().get(major)
    if entry:
        return BrowserSdkRelease(Version(entry["version"]), frozenset(entry["bundles"]))

    metrics.incr("js-sdk-loader.registry-miss", skip_internal=False)
    try:
        return BrowserSdkRelease(Version(settings.JS_SDK_LOADER_SDK_VERSION))
    except InvalidVersion:
        return None


def get_selected_browser_sdk_version(project_key: "ProjectKey") -> str:
    return project_key.data.get("browserSdkVersion") or get_default_sdk_version_for_project(
        project_key.project
    )


def get_default_sdk_version_for_project(project: "Project") -> str:
    version = project.get_option("sentry:default_loader_version")
    return version


def get_available_sdk_versions_for_project(project: "Project") -> list[str]:
    versions = project.get_option("sentry:loader_available_sdk_versions")
    return versions
