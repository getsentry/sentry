import pytest

from sentry.outage_detector.client_classes import (
    BACKEND,
    BROWSER,
    CLIENT_CLASSES,
    CLIENT_CLASSES_BY_PLATFORM,
    CLIENT_CLASSES_BY_SDK_NAME,
    FULL_STACK_SDK_NAMES,
    MOBILE,
    ClientClass,
    client_class_for,
)


def test_each_sdk_name_and_platform_has_one_class() -> None:
    sdk_names = [n for client_class in CLIENT_CLASSES for n in client_class.sdk_names]
    assert len(sdk_names) == len(set(sdk_names)) == len(CLIENT_CLASSES_BY_SDK_NAME)
    platforms = [p for client_class in CLIENT_CLASSES for p in client_class.platforms]
    assert len(platforms) == len(set(platforms)) == len(CLIENT_CLASSES_BY_PLATFORM)


def test_class_names_are_unique_and_key_safe() -> None:
    names = [client_class.name for client_class in CLIENT_CLASSES]
    assert len(names) == len(set(names))
    assert all(":" not in name for name in names)


@pytest.mark.parametrize(
    "sdk_name,platform,expected",
    [
        ("sentry.python.django", None, BACKEND),
        ("sentry.python", "python", BACKEND),
        ("sentry.javascript.node", None, BACKEND),
        ("sentry.javascript.node-light", "node", BACKEND),
        ("sentry.javascript.cloudflare", None, BACKEND),
        ("sentry.javascript.nitro", None, BACKEND),
        ("sentry.java.spring-boot.jakarta", "java", BACKEND),
        ("sentry.dotnet.aspnetcore", "csharp", BACKEND),
        ("sentry.java.android", "java", MOBILE),
        ("sentry.java.android.flutter", "java", MOBILE),
        ("sentry.cocoa", "cocoa", MOBILE),
        ("sentry.dart.flutter", "other", MOBILE),
        ("sentry.javascript.react-native", "javascript", MOBILE),
        ("sentry.dotnet.unity", "csharp", MOBILE),
        ("sentry.dotnet.maui", "csharp", MOBILE),
        ("sentry.dotnet.android", "csharp", MOBILE),
        ("sentry.dotnet.cocoa", "csharp", MOBILE),
        ("sentry.dotnet.xamarin-forms", "csharp", MOBILE),
        ("sentry.javascript.cordova", "javascript", MOBILE),
        ("sentry.javascript.react.capacitor", "javascript", MOBILE),
        ("sentry.javascript.angular.capacitor", "javascript", MOBILE),
        ("sentry.javascript.nuxt.capacitor", None, MOBILE),
        ("sentry.javascript.react.expo", "javascript", MOBILE),
        ("sentry.javascript.hono", None, BACKEND),
        ("sentry.dotnet.aspnetcore.blazor.webassembly", "csharp", BROWSER),
        ("sentry.javascript.react", None, BROWSER),
        ("sentry.javascript.browser", "javascript", BROWSER),
        ("sentry.javascript.angular-ivy", "javascript", BROWSER),
        ("sentry.javascript.nextjs", "node", BACKEND),
        ("sentry.javascript.nextjs", "javascript", BROWSER),
        ("sentry.javascript.react-router", "node", BACKEND),
        (None, "python", BACKEND),
        ("", "cocoa", MOBILE),
        (None, "native", None),
        (None, None, None),
        ("sentry", None, None),
        ("made.up", "made-up", None),
    ],
)
def test_client_class_for(
    sdk_name: str | None, platform: str | None, expected: ClientClass | None
) -> None:
    assert client_class_for(sdk_name, platform, None) == expected
    assert client_class_for(sdk_name, platform, "auto.http.browser") == expected


def test_full_stack_sdks_are_not_listed_in_a_class() -> None:
    assert not FULL_STACK_SDK_NAMES & set(CLIENT_CLASSES_BY_SDK_NAME)


@pytest.mark.parametrize("sdk_name", sorted(FULL_STACK_SDK_NAMES))
@pytest.mark.parametrize(
    "origin,expected",
    [
        ("auto.http.browser", BROWSER),
        ("auto.http.otel.node_fetch", BACKEND),
        ("auto.http.otel.http", BACKEND),
        ("auto.http.node_fetch", BACKEND),
        ("auto.http.client", BACKEND),
        ("auto.http.fetch", BACKEND),
        ("manual", BACKEND),
        (None, BACKEND),
    ],
)
def test_full_stack_sdk_class_comes_from_origin(
    sdk_name: str, origin: str | None, expected: ClientClass
) -> None:
    assert client_class_for(sdk_name, None, origin) == expected
    assert client_class_for(f"{sdk_name}.other", None, origin) == expected


@pytest.mark.parametrize("platform,expected", [("node", BACKEND), ("javascript", BROWSER)])
def test_full_stack_sdk_platform_comes_before_origin(platform: str, expected: ClientClass) -> None:
    assert client_class_for("sentry.javascript.nextjs", platform, "manual") == expected
    assert client_class_for("sentry.javascript.nextjs", platform, "auto.http.browser") == expected
