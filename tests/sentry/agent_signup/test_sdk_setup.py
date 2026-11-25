from sentry.agent_signup.sdk_setup import sdk_setup

DSN = "http://key@localhost:8000/1"


def test_python_snippet_has_dsn() -> None:
    setup = sdk_setup("python", DSN)
    assert setup["install"] == "pip install sentry-sdk"
    assert setup["code"] is not None
    assert DSN in setup["code"]
    assert setup["docs"] == "https://docs.sentry.io/platforms/python/"


def test_framework_falls_back_to_base_platform() -> None:
    setup = sdk_setup("python-django", DSN)
    assert setup["sdk"] == "sentry-sdk"


def test_javascript_framework_docs() -> None:
    setup = sdk_setup("javascript-vue", DSN)
    assert setup["sdk"] == "@sentry/browser"
    assert setup["docs"] == "https://docs.sentry.io/platforms/javascript/guides/vue/"


def test_react_has_its_own_sdk() -> None:
    assert sdk_setup("javascript-react", DSN)["sdk"] == "@sentry/react"


def test_go_braces_render() -> None:
    code = sdk_setup("go", DSN)["code"]
    assert code is not None
    assert f'sentry.ClientOptions{{Dsn: "{DSN}"}}' in code


def test_unknown_platform_points_at_docs() -> None:
    setup = sdk_setup("other", DSN)
    assert setup["code"] is None
    assert setup["docs"] == "https://docs.sentry.io/platforms/"
