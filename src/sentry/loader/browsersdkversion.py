import functools
import logging
import os
from typing import TYPE_CHECKING, TypedDict

import meteorjson as orjson
from django.conf import settings
from packaging.version import InvalidVersion, Version

import sentry

if TYPE_CHECKING:
    from sentry.models.project import Project
    from sentry.models.projectkey import ProjectKey

logger = logging.getLogger("sentry")

LOADER_FOLDER = os.path.abspath(os.path.join(os.path.dirname(sentry.__file__), "loader"))


class _Release(TypedDict):
    version: str
    # Bundle file name -> base64 sha384 of the file
    bundles: dict[str, str]


class _BundleManifest(TypedDict):
    # SDK major -> its newest stable release, written by `sentry.build._js_sdk_registry`
    versions: dict[str, _Release]


@functools.lru_cache(maxsize=1)
def load_bundle_manifest() -> _BundleManifest | None:
    try:
        with open(os.path.join(LOADER_FOLDER, "_bundles.json"), "rb") as f:
            return orjson.loads(f.read())
    except OSError:
        return None


def _get_release(major: int | str) -> _Release | None:
    manifest = load_bundle_manifest()
    return manifest["versions"].get(str(major)) if manifest else None


def get_available_bundles(version: Version) -> dict[str, str] | None:
    """Returns the CDN bundles published for `version` with their hashes, or None if unknown"""
    release = _get_release(version.major)
    if release is None or release["version"] != str(version):
        return None
    return release["bundles"] or None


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


def match_selected_version_to_browser_sdk_version(selected_version: str) -> Version | None:
    # "latest" was phased out before the v8 release of the JS SDK, so it stays pinned to v7.
    release = _get_release("7" if selected_version == "latest" else selected_version.split(".")[0])
    return Version(release["version"]) if release else None


def get_browser_sdk_version(project_key: "ProjectKey") -> Version | None:
    """Returns the SDK version to serve, or None if there is none to serve"""
    selected_version = get_selected_browser_sdk_version(project_key)

    try:
        version = match_selected_version_to_browser_sdk_version(selected_version)
    except Exception:
        logger.exception("error occurred while trying to read the js sdk bundle manifest")
        version = None

    if version is None:
        version = get_configured_sdk_version()
        # Every selectable major is in a correctly built manifest, so this means a broken build.
        logger.error(
            "js-sdk-loader.registry-miss",
            extra={
                "selected_version": selected_version,
                "fallback": "setting" if version else "none",
            },
        )
    return version


def get_configured_sdk_version() -> Version | None:
    """Returns the version that `JS_SDK_LOADER_SDK_VERSION` pins, if it's set and valid"""
    try:
        return Version(settings.JS_SDK_LOADER_SDK_VERSION)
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
