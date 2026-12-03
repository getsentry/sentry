from __future__ import annotations

import os.path
from dataclasses import dataclass

from cachetools.func import ttl_cache
from django.conf import settings

from sentry.utils import json


@dataclass
class FrontendVersions:
    commit_sha: str
    """
    The commit SHA of the currently deployed frontend version.
    """
    entrypoints: dict[str, str]
    """
    A mapping of unversioned entrypoint names to versioned entrypoints,
    containing a content-hash suffix.
    """


@ttl_cache(ttl=60)
def _frontend_versions() -> FrontendVersions | None:
    config = os.path.join(settings.CONF_DIR, "settings", "frontend", "frontend-versions.json")
    try:
        with open(config) as f:
            return FrontendVersions(**json.load(f))  # getsentry path
    except OSError:
        return None  # common case for self-hosted


def get_frontend_commit_sha() -> str | None:
    """
    Returns the commit SHA of the currently configured frontend-versions.
    """
    if versions := _frontend_versions():
        return versions.commit_sha
    return None


def get_frontend_app_asset_module_path(key: str) -> str:
    """
    Resolves an unversioned entrypoint key to the path of the asset within its
    module's dist directory, mapping to the hashed entrypoint when a frontend
    entrypoint versions config is provided.

    Example:
      get_frontend_app_asset_module_path('entrypoints/sentry.css')
      =>  "entrypoints/sentry.css"  (or "entrypoints-hashed/sentry.<hash>.css")
    """
    if not key.startswith("entrypoints/"):
        raise AssertionError(f"unexpected key: {key}")

    asset_path, key = key.split("/", 1)
    versions = _frontend_versions()

    # When a frontend entrypoint versions config is provided use to map the
    # asset file to a hashed entrypoint
    if versions:
        asset_path = "entrypoints-hashed"
        key = versions.entrypoints[key]

    return f"{asset_path}/{key}"


def get_frontend_app_asset_url(module: str, key: str) -> str:
    """
    Returns an asset URL that is unversioned. These assets should have a
    `Cache-Control: max-age=0, must-revalidate` so that clients must validate with the origin
    server before using their locally cached asset.

    Example:
      {% frontend_app_asset_url 'sentry' 'entrypoints/sentry.css' %}
      =>  "/_static/dist/sentry/entrypoints/sentry.css"
    """
    return "/".join(
        (
            settings.STATIC_FRONTEND_APP_URL.rstrip("/"),
            module,
            get_frontend_app_asset_module_path(key),
        )
    )


def get_frontend_dist_prefix() -> str:
    return f"{settings.STATIC_FRONTEND_APP_URL.rstrip('/')}/sentry/"


def get_asset_url(module: str, path: str) -> str:
    """
    Returns a versioned asset URL (located within Sentry's static files).

    Example:
    {% asset_url 'sentry' 'images/sentry.png' %}
    =>  "/_static/74d127b78dc7daf2c51f/sentry/images/sentry.png"
    """
    return "{}/{}/{}".format(settings.STATIC_URL.rstrip("/"), module, path.lstrip("/"))


def get_stable_image_url(module: str, path: str) -> str:
    """
    Returns an image URL that stays valid after later deploys, for content
    that outlives a deploy, such as emails. Only `<module>/images/` is
    published under STATIC_STABLE_IMAGES_URL.

    Example:
    {% absolute_stable_image_url 'sentry' 'images/email/foo.png' %}
    =>  "https://static.example.com/_stable/sentry/images/email/foo.png"
    """
    path = path.lstrip("/")
    if not path.startswith("images/"):
        raise AssertionError(f"unexpected path: {path}")
    if settings.STATIC_STABLE_IMAGES_URL is None:
        return get_asset_url(module, path)
    return "{}/{}/{}".format(settings.STATIC_STABLE_IMAGES_URL.rstrip("/"), module, path)
