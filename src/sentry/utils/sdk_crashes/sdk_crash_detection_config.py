from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import Enum, unique
from typing import TypedDict

from sentry import options
from sentry.utils.sdk_crashes.path_replacer import (
    FixedPathReplacer,
    KeepAfterPatternMatchPathReplacer,
    KeepFieldPathReplacer,
    PathReplacer,
)


@dataclass(frozen=True)
class FunctionAndPathPattern:
    """Both the function and path pattern must match for a frame to be considered a SDK frame."""

    function_pattern: str
    path_pattern: str


@dataclass(frozen=True)
class FunctionAndModulePattern:
    """Pattern for matching function and module to ignore SDK crashes.

    Use "*" as a wildcard to match any value.
    Examples:
    - FunctionAndModulePattern("specific.module", "invoke") - matches only "invoke" in "specific.module"
    - FunctionAndModulePattern("*", "invoke") - matches "invoke" in any module
    - FunctionAndModulePattern("specific.module", "*") - matches any function in "specific.module"
    """

    module_pattern: str
    function_pattern: str


@dataclass(frozen=True)
class StacktraceIgnoreMatcher:
    """Pattern group for ignoring SDK crashes based on the full stacktrace.

    Unlike the matchers in sdk_crash_ignore_matchers, which are only evaluated for frames up to
    the first SDK frame, a StacktraceIgnoreMatcher is evaluated against the entire stacktrace and
    only ignores the crash when *every* pattern in the group matches some frame. This is useful
    for crashes identified by a combination of frames rather than a single frame, e.g. an SDK
    crash dispatched through a specific caller chain.

    When require_sdk_frame_after is True, a frame matching the *last* pattern must additionally be
    directly followed by an SDK frame (its callee). This tightens the match to a caller that
    dispatches straight into SDK code, distinguishing it from a production caller chain that
    passes through the same frames before reaching app code.
    """

    patterns: tuple[FunctionAndPathPattern, ...]
    require_sdk_frame_after: bool = False

    def __post_init__(self) -> None:
        # An empty patterns tuple would make the detector's all(...) check vacuously true and
        # ignore every SDK crash, so reject it at construction time.
        if not self.patterns:
            raise ValueError("StacktraceIgnoreMatcher requires at least one pattern.")


@dataclass
class SDKFrameConfig:
    function_patterns: set[str]

    path_patterns: set[str]

    path_replacer: PathReplacer

    function_and_path_patterns: list[FunctionAndPathPattern] = field(default_factory=list)


@unique
class SdkName(Enum):
    Cocoa = "cocoa"
    ReactNative = "react-native"
    Java = "java"
    Native = "native"
    Dart = "dart"
    Dotnet = "dotnet"


@dataclass
class SDKCrashDetectionConfig:
    """The SDK crash detection configuration per SDK."""

    """The name of the SDK to detect crashes for."""
    sdk_name: SdkName
    """The project to save the detected SDK crashes to"""
    project_id: int
    """The percentage of events to sample. 0.0 = 0%, 0.5 = 50% 1.0 = 100%."""
    sample_rate: float
    """The organization allowlist to detect crashes for. If empty, all organizations are allowed. Use the sample_rate to disable the SDK crash detection for all organizations."""
    organization_allowlist: list[int]
    """The SDK names including their min versions to detect crashes for. For example, {"sentry.cocoa": "8.2.0", "sentry.cocoa.react-native": "8.2.0"}."""
    sdk_names: dict[str, str]
    """Whether to report fatal errors. If true, both unhandled and fatal errors are reported.
    If false, only unhandled errors are reported."""
    report_fatal_errors: bool
    """The mechanism types to ignore. For example, {"console", "unhandledrejection"}. If empty, all mechanism types are captured."""
    ignore_mechanism_type: set[str]
    """The mechanism types to capture. For example, {"ANR", "AppExitInfo"}. Useful when you want to detect events that are neither unhandled nor fatal."""
    allow_mechanism_type: set[str]
    """The system library path patterns to detect system frames. For example, `System/Library/*` """
    system_library_path_patterns: set[str]
    """The configuration for detecting SDK frames."""
    sdk_frame_config: SDKFrameConfig
    """The function and module patterns to ignore when detecting SDK crashes. For example, FunctionAndModulePattern("*", "**SentrySDK crash**") for any module with that function"""
    sdk_crash_ignore_matchers: set[FunctionAndModulePattern]
    """The function patterns to ignore when they are the only SDK frames in the stacktrace.
    These frames are typically SDK instrumentation frames that intercept calls, such as swizzling or monkey patching,
    but don't cause crashes themselves. If there are other SDK frames anywhere in the stacktrace, the crash is still
    reported as an SDK crash. For example, SentrySwizzleWrapper is used for method swizzling and shouldn't be reported
    as an SDK crash when it's the only SDK frame, since it's highly unlikely the crash stems from that code."""
    sdk_crash_ignore_when_only_sdk_frame_matchers: set[FunctionAndModulePattern] = field(
        default_factory=set
    )
    """Maps a tag value to function and module patterns. When the SDK frame closest to the crash
    matches one of the patterns, the crash is still reported, but tagged with sdk_crash_type set to
    that value. Use this for SDK frames that are most likely not the cause of the crash, but where
    we can't rule it out. For example, {"delegate-call": {...}} for SDK frames that mostly only call
    super or forward the call to a delegate."""
    sdk_crash_tag_matchers: dict[str, set[FunctionAndModulePattern]] = field(default_factory=dict)
    """Matcher groups evaluated against the full stacktrace. The crash is ignored when every
    pattern of any group matches some frame in the stacktrace (and, when a group sets
    require_sdk_frame_after, its last pattern is directly followed by an SDK frame). Use this for
    crashes that can only be identified by a combination of frames, e.g. Sentry.init being re-run
    by the React Native dev server (Metro) on hot reload, where init is dispatched directly
    through the device event emitter into SDK code — a path that never happens in production."""
    sdk_crash_ignore_stacktrace_matchers: set[StacktraceIgnoreMatcher] = field(default_factory=set)
    """The package names that identify the customer-facing hybrid SDK for an SDK event.
    Maps the event SDK name to the hybrid SDK name and package name."""
    hybrid_sdk_packages: dict[str, tuple[str, str]] = field(default_factory=dict)


class SDKCrashDetectionOptions(TypedDict):
    project_id: int
    sample_rate: float
    organization_allowlist: list[int]


def build_sdk_crash_detection_configs() -> Sequence[SDKCrashDetectionConfig]:
    configs: list[SDKCrashDetectionConfig] = []

    cocoa_options = _get_options(sdk_name=SdkName.Cocoa, has_organization_allowlist=False)

    if cocoa_options:
        # Since changing the debug image type to macho (https://github.com/getsentry/sentry-cocoa/pull/2701)
        # released in sentry-cocoa 8.2.0 (https://github.com/getsentry/sentry-cocoa/blob/main/CHANGELOG.md#820),
        # the frames contain the full paths required for detecting system frames in is_system_library_frame.
        # Therefore, we require at least sentry-cocoa 8.2.0.

        cocoa_min_sdk_version = "8.2.0"

        cocoa_config = SDKCrashDetectionConfig(
            sdk_name=SdkName.Cocoa,
            project_id=cocoa_options["project_id"],
            sample_rate=cocoa_options["sample_rate"],
            organization_allowlist=cocoa_options["organization_allowlist"],
            sdk_names={
                "sentry.cocoa": cocoa_min_sdk_version,
                "sentry.cocoa.capacitor": cocoa_min_sdk_version,
                "sentry.cocoa.react-native": cocoa_min_sdk_version,
                "sentry.cocoa.dotnet": cocoa_min_sdk_version,
                "sentry.cocoa.flutter": cocoa_min_sdk_version,
                "sentry.cocoa.kmp": cocoa_min_sdk_version,
                "sentry.cocoa.unity": cocoa_min_sdk_version,
                "sentry.cocoa.unreal": cocoa_min_sdk_version,
            },
            report_fatal_errors=False,
            ignore_mechanism_type=set(),
            # The Cocoa SDK reports the MetricKit diagnostics that don't terminate the app as
            # handled, so they are neither unhandled nor fatal. Allow them explicitly to find
            # hangs, excessive CPU usage, excessive disk writes, and slow app launches caused
            # by the SDK. MetricKit crashes and memory exceptions are unhandled and therefore
            # already detected.
            allow_mechanism_type={
                "mx_hang_diagnostic",
                "mx_cpu_exception",
                "mx_disk_write_exception",
                "mx_app_launch_diagnostic",
            },
            system_library_path_patterns={r"/System/Library/**", r"/usr/lib/**"},
            sdk_frame_config=SDKFrameConfig(
                function_patterns={
                    r"*sentrycrash*",
                    r"*\[Sentry*",
                    r"*(Sentry*)*",  # Objective-C class extension categories
                    r"SentryMX*",  # MetricKit Swift classes
                },
                path_patterns={"Sentry**"},
                path_replacer=FixedPathReplacer(path="Sentry.framework"),
            ),
            sdk_crash_ignore_matchers={
                # [SentrySDK crash] is a testing function causing a crash.
                # Therefore, we don't want to mark it a as a SDK crash.
                FunctionAndModulePattern(
                    module_pattern="*",
                    function_pattern="**SentrySDK crash**",
                ),
                # [SentrySDKInternal crash] is a testing function causing a crash.
                # Therefore, we don't want to mark it a as a SDK crash.
                FunctionAndModulePattern(
                    module_pattern="*",
                    function_pattern="**SentrySDKInternal crash**",
                ),
                # SentryCrashExceptionApplicationHelper._crashOnException calls abort() intentionally, which would cause false positives.
                FunctionAndModulePattern(
                    module_pattern="*",
                    function_pattern="**SentryCrashExceptionApplicationHelper _crashOnException**",
                ),
                # SentryCoreDataSwizzlingHelper sets up the swizzle that routes through
                # SentryCoreDataTracker. It always appears alongside the tracker frame and
                # never causes crashes itself, so it is unconditionally ignored to avoid
                # inflating the conditional SDK frame count in the detector.
                FunctionAndModulePattern(
                    module_pattern="*",
                    function_pattern="**SentryCoreDataSwizzlingHelper**",
                ),
            },
            sdk_crash_ignore_when_only_sdk_frame_matchers={
                # SentrySwizzleWrapper is used for method swizzling to intercept UI events.
                # When it's the only SDK frame, it's highly unlikely the crash stems from the SDK.
                # Only report as SDK crash if there are other SDK frames anywhere in the stacktrace.
                FunctionAndModulePattern(
                    module_pattern="*",
                    function_pattern="**SentrySwizzleWrapper**",
                ),
                # SentryCoreDataTracker swizzles NSManagedObjectContext save:/executeFetchRequest:
                # to add tracing spans. It transparently calls the original implementation.
                # Crashes inside CoreData internals (e.g., doesNotRecognizeSelector: during
                # merge policy resolution or validation logging) are app-level CoreData
                # misconfigurations, not SDK bugs.
                FunctionAndModulePattern(
                    module_pattern="*",
                    function_pattern="**SentryCoreDataTracker**",
                ),
                # CPPExceptionTerminate is our std::terminate handler installed by
                # SentryCrashMonitor_CPPException. It captures crash reports for unhandled
                # C++ exceptions but doesn't cause them. The crashes originate in system/app
                # code (Metal GPU drivers, pthread cleanup, objc_exception_rethrow).
                FunctionAndModulePattern(
                    module_pattern="*",
                    function_pattern="**CPPExceptionTerminate**",
                ),
            },
            hybrid_sdk_packages={
                "sentry.cocoa.flutter": ("sentry.dart.flutter", "pub:sentry_flutter"),
                "sentry.cocoa.react-native": (
                    "sentry.javascript.react-native",
                    "npm:@sentry/react-native",
                ),
            },
        )
        configs.append(cocoa_config)

    react_native_options = _get_options(
        sdk_name=SdkName.ReactNative, has_organization_allowlist=True
    )
    if react_native_options:
        react_native_config = SDKCrashDetectionConfig(
            sdk_name=SdkName.ReactNative,
            project_id=react_native_options["project_id"],
            sample_rate=react_native_options["sample_rate"],
            organization_allowlist=react_native_options["organization_allowlist"],
            # 4.0.0 was released in June 2022, see https://github.com/getsentry/sentry-react-native/releases/tag/4.0.0.
            # We require at least sentry-react-native 4.0.0 to only detect SDK crashes for not too old versions.
            sdk_names={
                "sentry.javascript.react-native": "4.0.0",
            },
            report_fatal_errors=False,
            # used by the JS/RN SDKs
            # https://github.com/getsentry/sentry-javascript/blob/dafd51054d8b2ab2030fa0b16ad0fd70493b6e08/packages/core/src/integrations/captureconsole.ts#L60
            # The Supabase integration intentionally reports failed Supabase responses via
            # captureException with an Error constructed inside SDK code, so the stack trace only
            # contains SDK frames. Hermes infers the frame's function name from the build (e.g.
            # `Reflect.apply.then$argument_0` or `Proxy$argument_1.apply`), so we ignore these
            # captures by their explicit mechanism type instead of by stack frame.
            # https://github.com/getsentry/sentry-javascript/blob/10.47.0/packages/core/src/integrations/supabase.ts
            ignore_mechanism_type={
                "console",
                "auto.db.supabase.auth",
                "auto.db.supabase.postgres",
            },
            allow_mechanism_type=set(),
            system_library_path_patterns={
                r"**/react-native/Libraries/**",
                r"**/react-native-community/**",
            },
            sdk_frame_config=SDKFrameConfig(
                function_patterns=set(),
                path_patterns={
                    # Development path
                    r"**/sentry-react-native/dist/**",
                    # Production paths taken from https://github.com/getsentry/sentry-react-native/blob/037d5fa2f38b02eaf4ca92fda569e0acfd6c3ebe/package.json#L68-L77
                    r"**/@sentry/react-native/**",
                    r"**/@sentry/browser/**",
                    r"**/@sentry/cli/**",
                    r"**/@sentry/core/**",
                    r"**/@sentry/hub/**",
                    r"**/@sentry/integrations/**",
                    r"**/@sentry/react/**",
                    r"**/@sentry/types/**",
                    r"**/@sentry/utils/**",
                },
                path_replacer=KeepAfterPatternMatchPathReplacer(
                    patterns={
                        r"\/sentry-react-native\/.*",
                        # We don't add the first / here because module isn't prefixed with /.
                        # We don't need to specify all production paths because the path replacer only runs for SDK frames.
                        r"@sentry\/*",
                    },
                    fallback_path="sentry-react-native",
                ),
            ),
            sdk_crash_ignore_matchers={
                # sentryWrapped rethrows the original error
                # https://github.com/getsentry/sentry-javascript/blob/a67ebc4f56fd20259bffbe194e8e92e968589c12/packages/browser/src/helpers.ts#L107
                FunctionAndModulePattern(
                    module_pattern="*",
                    function_pattern="sentryWrapped",
                ),
                # The fetch instrumentation wraps globalThis.fetch as a pass-through.
                # When a user's fetch call fails (e.g., "Failed to fetch" network errors),
                # the SDK wrapper frame appears in the stack but is not the cause.
                # The `fetch` wrapper rethrows synchronously, while the `<anonymous>` promise
                # rejection handler rethrows the error asynchronously (surfacing via
                # onunhandledrejection), so both pass-through frames must be ignored.
                # The leading `*` matches the module wherever it sits in the path: pnpm
                # (`.pnpm/@sentry+core@x/node_modules/@sentry/core/...`), nested copies
                # (`@sentry/react-native/node_modules/@sentry/core/...`), and bundler prefixes.
                # Older SDKs shipped the same instrumentation in @sentry/utils.
                # https://github.com/getsentry/sentry-javascript/blob/090d08c284089acf886d675f06cd516b3f6e06be/packages/core/src/instrument/fetch.ts
                FunctionAndModulePattern(
                    module_pattern="*@sentry/core/*/instrument/fetch*",
                    function_pattern="fetch",
                ),
                FunctionAndModulePattern(
                    module_pattern="*@sentry/core/*/instrument/fetch*",
                    function_pattern="<anonymous>",
                ),
                FunctionAndModulePattern(
                    module_pattern="*@sentry/utils/*/instrument/fetch*",
                    function_pattern="fetch",
                ),
                FunctionAndModulePattern(
                    module_pattern="*@sentry/utils/*/instrument/fetch*",
                    function_pattern="<anonymous>",
                ),
            },
            sdk_crash_ignore_stacktrace_matchers={
                # The React Native dev server (Metro) re-runs the app's entry code — including
                # Sentry.init and SDK integration setup — on hot reload / Fast Refresh by pushing
                # a message over its websocket. React Native delivers that message as a device
                # event (RCTDeviceEventEmitter#emit) to the WebSocket module's listener, which
                # dispatches straight into the SDK setup code. While the module graph is being
                # swapped, an imported binding is transiently undefined and SDK setup throws a
                # TypeError (observed in init, getDefaultIntegrations, _initNativeSdk, and
                # _encodedAuth via new URLSearchParams). This is a development-only artifact, not a
                # shippable SDK bug.
                #
                # We ignore an SDK crash only when its stacktrace contains both the device event
                # emit and the React Native WebSocket listener AND that listener dispatches
                # directly into an SDK frame (require_sdk_frame_after). The direct dispatch is the
                # Metro module re-evaluation signature: in production the same two frames appear
                # for every incoming websocket message, but the listener calls the app's own
                # onmessage handler (app code) before any SDK frame, so a genuine SDK crash reached
                # from a production websocket handler is not ignored. Crashes reached from app
                # startup (no dev-server websocket frames) also remain detectable. The crashing SDK
                # frame is intentionally not pinned by pattern, since it varies across reloads.
                StacktraceIgnoreMatcher(
                    patterns=(
                        # React Native's native device event emitter dispatching the event.
                        FunctionAndPathPattern(
                            function_pattern="RCTDeviceEventEmitterImpl#emit",
                            path_pattern="**/react-native/Libraries/EventEmitter/RCTDeviceEventEmitter.js",
                        ),
                        # The React Native WebSocket module's listener that receives the dev-server
                        # (Metro) message and dispatches directly into the re-run SDK setup code.
                        # Kept last: require_sdk_frame_after anchors the SDK-frame adjacency check
                        # on this frame.
                        FunctionAndPathPattern(
                            function_pattern="_eventEmitter.addListener$argument_1",
                            path_pattern="**/react-native/Libraries/WebSocket/WebSocket.js",
                        ),
                    ),
                    require_sdk_frame_after=True,
                ),
                # The Supabase integration wraps PostgREST queries via a Proxy on `.then()` and
                # captures failed queries via captureException. The Error is constructed inside SDK
                # code (`new Error(res.error.message)`), so its stack trace contains only SDK frames,
                # triggering SDK-crash false positives. Match the frame by path rather than `module`,
                # which real React Native / Hermes frames don't carry (the path lives in
                # `filename`/`abs_path`). A single supabase frame identifies the intentional capture,
                # so we don't require a following SDK frame.
                # https://github.com/getsentry/sentry-javascript/blob/10.47.0/packages/core/src/integrations/supabase.ts
                StacktraceIgnoreMatcher(
                    patterns=(
                        FunctionAndPathPattern(
                            function_pattern="Reflect.apply.then$argument_0",
                            path_pattern="**/@sentry/core/**/integrations/supabase*",
                        ),
                    ),
                    require_sdk_frame_after=False,
                ),
            },
        )
        configs.append(react_native_config)

    # 0.6.0 was released in Feb 2023, see https://github.com/getsentry/sentry-native/releases/tag/0.6.0.
    native_min_sdk_version = "0.6.0"

    java_options = _get_options(sdk_name=SdkName.Java, has_organization_allowlist=True)
    if java_options:
        # The sentry-java SDK sends SDK frames for uncaught exceptions since 7.0.0, which is required for detecting SDK crashes.
        # 7.0.0 was released in Nov 2023, see https://github.com/getsentry/sentry-java/releases/tag/7.0.0
        java_min_sdk_version = "7.0.0"

        java_config = SDKCrashDetectionConfig(
            sdk_name=SdkName.Java,
            project_id=java_options["project_id"],
            sample_rate=java_options["sample_rate"],
            organization_allowlist=java_options["organization_allowlist"],
            hybrid_sdk_packages={
                "sentry.java.android.flutter": ("sentry.dart.flutter", "pub:sentry_flutter"),
                "sentry.java.android.react-native": (
                    "sentry.javascript.react-native",
                    "npm:@sentry/react-native",
                ),
            },
            sdk_names={
                "sentry.java.android": java_min_sdk_version,
                "sentry.java.android.capacitor": java_min_sdk_version,
                "sentry.java.android.dotnet": java_min_sdk_version,
                "sentry.java.android.flutter": java_min_sdk_version,
                "sentry.java.android.kmp": java_min_sdk_version,
                "sentry.java.android.react-native": java_min_sdk_version,
                "sentry.java.android.timber": java_min_sdk_version,
                "sentry.java.android.unity": java_min_sdk_version,
                "sentry.java.android.unreal": java_min_sdk_version,
                "sentry.java.jul": java_min_sdk_version,
                "sentry.java.kmp": java_min_sdk_version,
                "sentry.java.log4j2": java_min_sdk_version,
                "sentry.java.logback": java_min_sdk_version,
                "sentry.java.opentelemetry.agent": java_min_sdk_version,
                "sentry.java.spring": java_min_sdk_version,
                "sentry.java.spring-boot": java_min_sdk_version,
                "sentry.java.spring-boot.jakarta": java_min_sdk_version,
                "sentry.java.spring.jakarta": java_min_sdk_version,
                # Required for getting Android Runtime Tracer crashes.
                # This is the same as for the native SDK Crash Detection Config
                "sentry.native.android": native_min_sdk_version,
            },
            report_fatal_errors=False,
            ignore_mechanism_type=set(),
            allow_mechanism_type={"ANR", "AppExitInfo"},
            system_library_path_patterns={
                r"java.**",
                r"javax.**",
                r"android.**",
                r"androidx.**",
                r"com.android.internal.**",
                r"kotlin.**",
                r"dalvik.**",
                r"/apex/com.android.*/lib*/**",
            },
            sdk_frame_config=SDKFrameConfig(
                function_patterns=set(),
                path_patterns={
                    r"io.sentry.**",
                },
                # The Android Runtime Tracer can crash when users enable profiling in the
                # Sentry Android SDK. While the Sentry Android SDK doesn't directly cause
                # these crashes, we must know when they occur. As Sentry doesn't appear in
                # the stacktrace, we filter for the following specific methods in the
                # specified Android apex packages.
                function_and_path_patterns=[
                    FunctionAndPathPattern(
                        function_pattern=r"*pthread_getcpuclockid*",
                        path_pattern=r"/apex/com.android.runtime/lib64/bionic/libc.so",
                    ),
                    FunctionAndPathPattern(
                        function_pattern=r"*art::Trace::StopTracing*",
                        path_pattern=r"/apex/com.android.art/lib64/libart.so",
                    ),
                    FunctionAndPathPattern(
                        function_pattern=r"*art::Thread::DumpState*",
                        path_pattern=r"/apex/com.android.art/lib64/libart.so",
                    ),
                ],
                path_replacer=KeepFieldPathReplacer(fields={"module", "filename", "package"}),
            ),
            sdk_crash_ignore_matchers={
                FunctionAndModulePattern(
                    module_pattern="io.sentry.graphql.SentryInstrumentation",
                    function_pattern="lambda$instrumentExecutionResult$0",
                ),
                FunctionAndModulePattern(
                    module_pattern="io.sentry.graphql.SentryGraphqlInstrumentation",
                    function_pattern="instrumentExecutionResultComplete",
                ),
                # WindowCallbackAdapter just forwards the calls to the next callback in the chain.
                # It does not cause crashes/ANRs itself.
                FunctionAndModulePattern(
                    module_pattern="io.sentry.android.core.internal.gestures.WindowCallbackAdapter",
                    function_pattern="*",
                ),
                # All functions that we delegate to are inside lambdas, so we ignore them.
                FunctionAndModulePattern(
                    module_pattern="io.sentry.android.sqlite.SentrySupportSQLiteStatement$*",
                    function_pattern="invoke",
                ),
                # Our wrapper class does not override beginTransaction, so we ignore it.
                FunctionAndModulePattern(
                    module_pattern="io.sentry.android.sqlite.SentrySupportSQLiteDatabase",
                    function_pattern="beginTransaction*",
                ),
                # Our wrapper class does not override any move* methods, so we ignore it.
                FunctionAndModulePattern(
                    module_pattern="io.sentry.android.sqlite.SentryCrossProcessCursor",
                    function_pattern="move*",
                ),
                # Our wrapper class does not override endTransaction, so we ignore it.
                FunctionAndModulePattern(
                    module_pattern="io.sentry.android.sqlite.SentrySupportSQLiteDatabase",
                    function_pattern="endTransaction",
                ),
                # MainLooperHandler.post only forwards to android.os.Handler.post.
                FunctionAndModulePattern(
                    module_pattern="io.sentry.android.core.MainLooperHandler",
                    function_pattern="post",
                ),
                # Our content providers only call super.attachInfo after validating the authority.
                # The exception they throw for a missing applicationId is a manifest
                # misconfiguration of the app, not an SDK crash.
                FunctionAndModulePattern(
                    module_pattern="io.sentry.android.core.SentryInitProvider",
                    function_pattern="attachInfo",
                ),
                FunctionAndModulePattern(
                    module_pattern="io.sentry.android.core.SentryPerformanceProvider",
                    function_pattern="attachInfo",
                ),
                # FixedWindowCallback just forwards the calls to the next callback in the chain.
                FunctionAndModulePattern(
                    module_pattern="io.sentry.android.replay.util.FixedWindowCallback",
                    function_pattern="*",
                ),
            },
            sdk_crash_tag_matchers={
                "delegate-call": {
                    # SentrySupportSQLiteOpenHelper delegates to the wrapped
                    # SupportSQLiteOpenHelper. The database getters lazily wrap
                    # delegate.writableDatabase/readableDatabase.
                    FunctionAndModulePattern(
                        module_pattern="io.sentry.android.sqlite.SentrySupportSQLiteOpenHelper*",
                        function_pattern="*",
                    ),
                    # The public log methods of SentryLogcatAdapter add a breadcrumb and a log,
                    # and then forward the call to android.util.Log.
                    *(
                        FunctionAndModulePattern(
                            module_pattern="io.sentry.android.core.SentryLogcatAdapter",
                            function_pattern=log_function,
                        )
                        for log_function in ("v", "d", "i", "w", "e", "wtf")
                    ),
                    # Our window callbacks record a copy of the touch event and then forward it
                    # to the next callback in the chain. A crash while copying or recycling the
                    # event is extremely unlikely, so these crashes are most likely not SDK
                    # crashes.
                    FunctionAndModulePattern(
                        module_pattern="io.sentry.android.core.internal.gestures.SentryWindowCallback",
                        function_pattern="dispatchTouchEvent",
                    ),
                    FunctionAndModulePattern(
                        module_pattern="io.sentry.android.replay.gestures.GestureRecorder$SentryReplayGestureRecorder",
                        function_pattern="dispatchTouchEvent",
                    ),
                },
            },
        )
        configs.append(java_config)

    native_options = _get_options(sdk_name=SdkName.Native, has_organization_allowlist=True)

    if native_options:
        native_config = SDKCrashDetectionConfig(
            sdk_name=SdkName.Native,
            project_id=native_options["project_id"],
            sample_rate=native_options["sample_rate"],
            organization_allowlist=native_options["organization_allowlist"],
            sdk_names={
                "sentry.native": native_min_sdk_version,
                "sentry.native.android": native_min_sdk_version,
                "sentry.native.android.capacitor": native_min_sdk_version,
                "sentry.native.android.flutter": native_min_sdk_version,
                "sentry.native.android.react-native": native_min_sdk_version,
                "sentry.native.android.unity": native_min_sdk_version,
                "sentry.native.android.unreal": native_min_sdk_version,
                "sentry.native.dotnet": native_min_sdk_version,
                "sentry.native.unity": native_min_sdk_version,
                "sentry.native.unreal": native_min_sdk_version,
            },
            report_fatal_errors=False,
            ignore_mechanism_type=set(),
            allow_mechanism_type=set(),
            system_library_path_patterns={
                # well known locations for unix paths
                r"/lib/**",
                r"/usr/lib/**",
                r"/usr/local/lib/**",
                r"/usr/local/Cellar/**",
                r"linux-gate.so*",
                # others
                r"/System/Library/Frameworks/**",  # macOS
                r"C:/Windows/**",
                r"/system/**",
                r"/vendor/**",
                r"**/libart.so",
                r"/apex/com.android.*/lib*/**",  # Android
            },
            sdk_frame_config=SDKFrameConfig(
                function_patterns={
                    r"sentry_*",  # public interface
                    r"sentry__*",  # module level interface
                    r"Java_io_sentry_android_ndk_*",  # JNI interface
                },
                path_patterns=set(),
                path_replacer=KeepAfterPatternMatchPathReplacer(
                    patterns={
                        r"sentry_.*",
                    },
                    fallback_path="sentry",
                ),
            ),
            sdk_crash_ignore_matchers=set(),
        )
        configs.append(native_config)

    dart_options = _get_options(sdk_name=SdkName.Dart, has_organization_allowlist=True)

    if dart_options:
        # Since 8.2.0 the Dart SDK sends SDK frames, which is required;
        # see https://github.com/getsentry/sentry-dart/releases/tag/8.2.0
        dart_min_sdk_version = "8.2.1"

        dart_config = SDKCrashDetectionConfig(
            sdk_name=SdkName.Dart,
            project_id=dart_options["project_id"],
            sample_rate=dart_options["sample_rate"],
            organization_allowlist=dart_options["organization_allowlist"],
            sdk_names={
                "sentry.dart": dart_min_sdk_version,
                "sentry.dart.flutter": dart_min_sdk_version,
            },
            report_fatal_errors=True,
            ignore_mechanism_type=set(),
            allow_mechanism_type=set(),
            system_library_path_patterns={
                # Dart
                r"org-dartlang-sdk:///**",
                r"dart:**/**",
                # Flutter
                r"**/packages/flutter/**",
                r"package:flutter/**",
            },
            sdk_frame_config=SDKFrameConfig(
                function_patterns=set(),
                path_patterns={
                    # non-obfuscated builds
                    r"package:sentry/**",  # sentry-dart
                    r"package:sentry_flutter/**",  # sentry-dart-flutter
                    # sentry-dart packages
                    r"package:sentry_logging/**",
                    r"package:sentry_dio/**",
                    r"package:sentry_file/**",
                    r"package:sentry_sqflite/**",
                    r"package:sentry_drift/**",
                    r"package:sentry_hive/**",
                    r"package:sentry_isar/**",
                    r"package:sentry_link/**",
                    r"package:sentry_firebase_remote_config/**",
                    # obfuscated builds
                    r"/**/.pub-cache/**/sentry**",
                },
                path_replacer=KeepFieldPathReplacer(fields={"package", "filename", "abs_path"}),
            ),
            sdk_crash_ignore_matchers={
                # getCurrentStackTrace is always part of the stacktrace when the SDK captures the stacktrace,
                # and would cause false positives. Therefore, we ignore it.
                FunctionAndModulePattern(
                    module_pattern="*",
                    function_pattern="getCurrentStackTrace",
                ),
                # Ignore handleDrawFrame and handleBeginFrame to avoid false positives.
                # In the Sentry Flutter SDK, we override the handleDrawFrame and handleBeginFrame methods,
                # add our custom implementation on top to instrument frame tracking and then forward the calls to Flutter.
                # However every custom implementation is try/catch guarded so no exception can be thrown.
                FunctionAndModulePattern(
                    module_pattern="*",
                    function_pattern="SentryWidgetsBindingMixin.handleDrawFrame",
                ),
                FunctionAndModulePattern(
                    module_pattern="*",
                    function_pattern="SentryWidgetsBindingMixin.handleBeginFrame",
                ),
                # Since 10.0.0-alpha.7, the Sentry Flutter SDK also overrides drawFrame and
                # attachToBuildOwner to record app start. Both only forward to Flutter (try/finally,
                # no catch), so any error Flutter throws while building, laying out, or attaching
                # widgets has one of them as the first SDK frame, causing false positives. Errors
                # in the SDK's own recorder code still have the recorder as the first SDK frame.
                FunctionAndModulePattern(
                    module_pattern="*",
                    function_pattern="SentryWidgetsBindingMixin.drawFrame",
                ),
                FunctionAndModulePattern(
                    module_pattern="*",
                    function_pattern="SentryWidgetsBindingMixin.attachToBuildOwner",
                ),
                # This is the integration responsible for reporting unhandled errors.
                # For certain errors the frame is sometimes included in the stacktrace which leads to false positives.
                FunctionAndModulePattern(
                    module_pattern="*",
                    function_pattern="FlutterErrorIntegration.call.<fn>",
                ),
            },
        )
        configs.append(dart_config)

    dotnet_options = _get_options(sdk_name=SdkName.Dotnet, has_organization_allowlist=True)

    if dotnet_options:
        # Unity SDK contains .NET SDK, so the versions must match. 0.24.0 Unity release was
        # based on 3.22.0 .NET release. From that point on SDK names and frames should be consistent.
        dotnet_min_sdk_version = "3.22.0"
        unity_min_sdk_version = "0.24.0"

        dotnet_config = SDKCrashDetectionConfig(
            sdk_name=SdkName.Dotnet,
            project_id=dotnet_options["project_id"],
            sample_rate=dotnet_options["sample_rate"],
            organization_allowlist=dotnet_options["organization_allowlist"],
            sdk_names={
                "sentry.dotnet": dotnet_min_sdk_version,
                "sentry.dotnet.android": dotnet_min_sdk_version,
                "sentry.dotnet.aspnet": dotnet_min_sdk_version,
                "sentry.dotnet.aspnetcore": dotnet_min_sdk_version,
                "sentry.dotnet.aspnetcore.grpc": dotnet_min_sdk_version,
                "sentry.dotnet.cocoa": dotnet_min_sdk_version,
                "sentry.dotnet.ef": dotnet_min_sdk_version,
                "sentry.dotnet.extensions.logging": dotnet_min_sdk_version,
                "sentry.dotnet.google-cloud-function": dotnet_min_sdk_version,
                "sentry.dotnet.log4net": dotnet_min_sdk_version,
                "sentry.dotnet.maui": dotnet_min_sdk_version,
                "sentry.dotnet.nlog": dotnet_min_sdk_version,
                "sentry.dotnet.serilog": dotnet_min_sdk_version,
                "sentry.dotnet.xamarin": dotnet_min_sdk_version,
                "sentry.dotnet.xamarin-forms": dotnet_min_sdk_version,
                "sentry.dotnet.unity": unity_min_sdk_version,
                "sentry.unity": unity_min_sdk_version,
                "sentry.unity.lite": unity_min_sdk_version,
            },
            # Report fatal errors, since there are no crashes in Unity
            report_fatal_errors=True,
            ignore_mechanism_type=set(),
            allow_mechanism_type=set(),
            system_library_path_patterns={
                # .NET System libraries
                r"System.**",
                r"Microsoft.**",
                r"mscorlib**",
                r"netstandard**",
                # Unity engine libraries
                r"UnityEngine.**",
                r"UnityEditor.**",
                # Common .NET Core/Framework paths
                r"**.NETCoreApp**",
                r"**.NETFramework**",
                r"**.NETStandard**",
            },
            sdk_frame_config=SDKFrameConfig(
                function_patterns=set(),
                path_patterns={
                    # Main Sentry .NET SDK modules
                    r"Sentry.**",
                    # Unity-specific Sentry paths (for cases where abs_path is available)
                    r"**/sentry-unity/**",
                    r"**/sentry-dotnet/**",
                },
                path_replacer=KeepFieldPathReplacer(fields={"module", "package", "filename"}),
            ),
            sdk_crash_ignore_matchers={
                FunctionAndModulePattern(
                    module_pattern="Sentry.Samples.**",
                    function_pattern="*",
                ),
            },
        )
        configs.append(dotnet_config)

    return configs


def _get_options(
    sdk_name: SdkName, has_organization_allowlist: bool
) -> SDKCrashDetectionOptions | None:
    options_prefix = f"issues.sdk_crash_detection.{sdk_name.value}"

    project_id = options.get(f"{options_prefix}.project_id")
    if not project_id:
        return None

    sample_rate = options.get(f"{options_prefix}.sample_rate")
    if not sample_rate:
        return None

    organization_allowlist: list[int] = []
    if has_organization_allowlist:
        organization_allowlist = options.get(f"{options_prefix}.organization_allowlist")

    return SDKCrashDetectionOptions(
        project_id=project_id,
        sample_rate=sample_rate,
        organization_allowlist=organization_allowlist,
    )
