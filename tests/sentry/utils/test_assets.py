from __future__ import annotations

import pathlib
from collections.abc import Generator
from unittest import mock

import pytest
from django.conf import settings

from sentry.utils import assets


@pytest.fixture(autouse=True)
def reset_cache() -> Generator[None]:
    # https://github.com/python/mypy/issues/5107
    assets._frontend_versions.cache_clear()  # type: ignore[attr-defined]
    yield
    assets._frontend_versions.cache_clear()  # type: ignore[attr-defined]


@pytest.fixture
def self_hosted(tmp_path: pathlib.Path) -> Generator[None]:
    with mock.patch.object(settings, "STATIC_FRONTEND_APP_URL", "/_static/dist/"):
        conf_dir = tmp_path.joinpath("conf")
        conf_dir.mkdir()
        with mock.patch.object(settings, "CONF_DIR", conf_dir):
            yield


@pytest.fixture
def getsentry_no_configmap(tmp_path: pathlib.Path) -> Generator[None]:
    # shouldn't actually happen -- but make sure it still works!
    with mock.patch.object(
        settings, "STATIC_FRONTEND_APP_URL", "https://static.example.com/_static/dist/"
    ):
        conf_dir = tmp_path.joinpath("conf")
        conf_dir.mkdir()
        with mock.patch.object(settings, "CONF_DIR", conf_dir):
            yield


@pytest.fixture
def getsentry(tmp_path: pathlib.Path) -> Generator[None]:
    with mock.patch.object(
        settings, "STATIC_FRONTEND_APP_URL", "https://static.example.com/_static/dist/"
    ):
        conf_dir = tmp_path.joinpath("conf")
        conf_dir.mkdir()
        conf_dir.joinpath("settings/frontend").mkdir(parents=True)
        conf_dir.joinpath("settings/frontend/frontend-versions.json").write_text(
            '{"entrypoints": {"app.js": "app-deadbeef.js", "app.css": "app-cafecafe.css"}, "commit_sha": "8badf00d"}'
        )
        with mock.patch.object(settings, "CONF_DIR", conf_dir):
            yield


@pytest.mark.usefixtures("self_hosted")
def test_frontend_app_asset_url_self_hosted() -> None:
    ret = assets.get_frontend_app_asset_url("sentry", "entrypoints/app.js")
    assert ret == "/_static/dist/sentry/entrypoints/app.js"


@pytest.mark.usefixtures("getsentry_no_configmap")
def test_frontend_app_asset_url_getsentry_no_configmap() -> None:
    ret = assets.get_frontend_app_asset_url("sentry", "entrypoints/app.js")
    assert ret == "https://static.example.com/_static/dist/sentry/entrypoints/app.js"


@pytest.mark.usefixtures("getsentry")
def test_frontend_app_asset_url_getsentry() -> None:
    ret = assets.get_frontend_app_asset_url("sentry", "entrypoints/app.js")
    assert (
        ret == "https://static.example.com/_static/dist/sentry/entrypoints-hashed/app-deadbeef.js"
    )


@pytest.mark.usefixtures("getsentry")
def test_frontend_commit_sha_getsentry() -> None:
    ret = assets.get_frontend_commit_sha()
    assert ret == "8badf00d"


def test_stable_image_url_falls_back_to_versioned_asset_url() -> None:
    with (
        mock.patch.object(settings, "STATIC_STABLE_IMAGES_URL", None),
        mock.patch.object(settings, "STATIC_URL", "/_static/abc123/"),
    ):
        ret = assets.get_stable_image_url("sentry", "images/email/logo.png")
    assert ret == "/_static/abc123/sentry/images/email/logo.png"


def test_stable_image_url_getsentry() -> None:
    with mock.patch.object(
        settings, "STATIC_STABLE_IMAGES_URL", "https://static.example.com/_stable/"
    ):
        ret = assets.get_stable_image_url("sentry", "/images/email/logo.png")
    assert ret == "https://static.example.com/_stable/sentry/images/email/logo.png"


def test_stable_image_url_rejects_non_image_paths() -> None:
    with pytest.raises(AssertionError):
        assets.get_stable_image_url("sentry", "entrypoints/app.js")
