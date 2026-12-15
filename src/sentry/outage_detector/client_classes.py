from dataclasses import dataclass

import msgspec

from sentry.outage_detector.checks import MinActiveOrgs, VolumeReady, WindowCheck
from sentry.outage_detector.ready import FixedDelay, ReadyRule, VolumeGated
from sentry.outage_detector.settings import DEFAULT_SETTINGS, ClassSettings


@dataclass(frozen=True)
class ClientClass:
    """Where calls come from. Each class has its own Redis keys and baselines."""

    name: str
    # A name also matches the SDKs under it, so `sentry.cocoa` matches `sentry.cocoa.flutter`.
    sdk_names: frozenset[str]
    # Only used for SDKs we don't list, and for full-stack SDKs.
    platforms: frozenset[str]
    ready_rule: ReadyRule
    window_checks: tuple[WindowCheck, ...]
    # Name of the Dict option that overrides this class's detector settings.
    thresholds_option: str
    # The option's overrides apply on top of these.
    default_settings: ClassSettings = DEFAULT_SETTINGS


# A network blip on a phone or a laptop can fail two windows in a row, so fast confirm needs three.
CLIENT_DEFAULT_SETTINGS = msgspec.structs.replace(DEFAULT_SETTINGS, fast_confirm_seconds=90)


BACKEND = ClientClass(
    name="backend",
    sdk_names=frozenset(
        ["sentry.python", "sentry.ruby", "sentry.php", "sentry.go", "sentry.java", "sentry.dotnet"]
        + ["sentry.elixir", "sentry.rust", "sentry.javascript.node", "sentry.javascript.node-light"]
        + ["sentry.javascript.bun", "sentry.javascript.deno", "sentry.javascript.cloudflare"]
        + ["sentry.javascript.aws-serverless", "sentry.javascript.google-cloud-serverless"]
        + ["sentry.javascript.nestjs", "sentry.javascript.vercel-edge"]
        + ["sentry.javascript.hono", "sentry.javascript.node-core", "sentry.javascript.elysia"]
        + ["sentry.javascript.nitro"]
    ),
    platforms=frozenset({"csharp", "elixir", "go", "java", "node", "php", "python", "ruby"}),
    ready_rule=VolumeGated(),
    window_checks=(VolumeReady(), MinActiveOrgs()),
    thresholds_option="outage_detector.thresholds.backend",
)
MOBILE = ClientClass(
    name="mobile",
    sdk_names=frozenset(
        [
            "sentry.cocoa",
            "sentry.java.android",
            "sentry.dart.flutter",
            "sentry.kotlin.multiplatform",
        ]
        + ["sentry.javascript.react-native", "sentry.javascript.capacitor", "sentry.unity"]
        + ["sentry.dotnet.unity", "sentry.dotnet.maui", "sentry.dotnet.xamarin"]
        + ["sentry.dotnet.xamarin-forms", "sentry.dotnet.android", "sentry.dotnet.cocoa"]
        + ["sentry.javascript.cordova", "sentry.javascript.react.expo"]
        # Capacitor apps that use a web framework run in a phone's webview.
        + ["sentry.javascript.browser.capacitor", "sentry.javascript.react.capacitor"]
        + ["sentry.javascript.angular.capacitor", "sentry.javascript.vue.capacitor"]
        + ["sentry.javascript.nuxt.capacitor"]
    ),
    platforms=frozenset({"cocoa"}),
    # Client networks and ad blockers make volume swing, so these wait a fixed time.
    ready_rule=FixedDelay(),
    window_checks=(MinActiveOrgs(),),
    thresholds_option="outage_detector.thresholds.mobile",
    default_settings=CLIENT_DEFAULT_SETTINGS,
)
BROWSER = ClientClass(
    name="browser",
    sdk_names=frozenset(
        ["sentry.javascript.browser", "sentry.javascript.react", "sentry.javascript.vue"]
        + ["sentry.javascript.angular", "sentry.javascript.svelte", "sentry.javascript.ember"]
        + ["sentry.javascript.gatsby", "sentry.javascript.electron"]
        + ["sentry.dotnet.aspnetcore.blazor.webassembly"]
    ),
    platforms=frozenset({"javascript"}),
    ready_rule=FixedDelay(),
    window_checks=(MinActiveOrgs(),),
    thresholds_option="outage_detector.thresholds.browser",
    default_settings=CLIENT_DEFAULT_SETTINGS,
)

# These run in the browser and on the server.
FULL_STACK_SDK_NAMES = frozenset(
    ["sentry.javascript.nextjs", "sentry.javascript.nuxt", "sentry.javascript.sveltekit"]
    + ["sentry.javascript.remix", "sentry.javascript.react-router", "sentry.javascript.astro"]
    + ["sentry.javascript.solidstart", "sentry.javascript.solid", "sentry.javascript.effect"]
    + ["sentry.javascript.tanstackstart-react"]
)
# The JS SDK's fetch and XHR spans in the browser. Its server-side spans have other origins.
BROWSER_ORIGINS = frozenset({"auto.http.browser"})

CLIENT_CLASSES: tuple[ClientClass, ...] = (BACKEND, MOBILE, BROWSER)

CLIENT_CLASSES_BY_SDK_NAME: dict[str, ClientClass] = {
    name: client_class for client_class in CLIENT_CLASSES for name in client_class.sdk_names
}
CLIENT_CLASSES_BY_PLATFORM: dict[str, ClientClass] = {
    platform: client_class for client_class in CLIENT_CLASSES for platform in client_class.platforms
}


MAX_SDK_NAME_LENGTH = 100


def client_class_for(
    sdk_name: str | None, platform: str | None, origin: str | None
) -> ClientClass | None:
    """The class of the longest listed prefix of the SDK name, else of the platform.

    A full-stack SDK with no listed platform gets its class from the span's origin.
    """
    # Real SDK names are short; a long one is junk and walking it would be slow.
    name = sdk_name if sdk_name and len(sdk_name) <= MAX_SDK_NAME_LENGTH else ""
    while name and name not in FULL_STACK_SDK_NAMES:
        client_class = CLIENT_CLASSES_BY_SDK_NAME.get(name)
        if client_class is not None:
            return client_class
        name = name.rpartition(".")[0]
    client_class = CLIENT_CLASSES_BY_PLATFORM.get(platform) if platform else None
    if client_class is None and name:
        return BROWSER if origin in BROWSER_ORIGINS else BACKEND
    return client_class
