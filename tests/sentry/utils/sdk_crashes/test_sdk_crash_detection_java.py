from collections.abc import Callable, Sequence
from functools import wraps
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from fixtures.sdk_crash_detection.crash_event_android import (
    get_apex_crash_event,
    get_crash_event,
    get_crash_event_with_frames,
    get_exception,
    get_frames,
)
from sentry.services.eventstore.models import Event
from sentry.testutils.helpers.options import override_options
from sentry.testutils.pytest.fixtures import django_db_all
from sentry.utils.safe import get_path, set_path
from sentry.utils.sdk_crashes.sdk_crash_detection import sdk_crash_detection
from sentry.utils.sdk_crashes.sdk_crash_detection_config import (
    SDKCrashDetectionConfig,
    SdkName,
    build_sdk_crash_detection_configs,
)
from sentry.utils.sdk_crashes.sdk_crash_detector import SDKCrashDetector


def decorators(func: Callable[..., Any]) -> Any:
    @wraps(func)
    @django_db_all
    @pytest.mark.snuba
    @patch("random.random", return_value=0.1)
    @patch("sentry.utils.sdk_crashes.sdk_crash_detection.sdk_crash_detection.sdk_crash_reporter")
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        return func(*args, **kwargs)

    return wrapper


@pytest.fixture
def configs() -> Sequence[SDKCrashDetectionConfig]:
    with override_options(
        {
            "issues.sdk_crash_detection.java.project_id": 3,
            "issues.sdk_crash_detection.java.sample_rate": 0.3,
            "issues.sdk_crash_detection.java.organization_allowlist": [2],
        }
    ):
        return build_sdk_crash_detection_configs()


@pytest.mark.parametrize(
    ["sdk_frame_module", "system_frame_module", "detected"],
    [
        (
            "io.sentry.Hub",
            "java.lang.reflect.Method",
            True,
        ),
        (
            "io.sentry.Client",
            "javax.some.Method",
            True,
        ),
        (
            "io.sentry.Hub",
            "android.app.ActivityThread",
            True,
        ),
        (
            "io.sentry.Hub",
            "com.android.internal.os.RuntimeInit$MethodAndArgsCaller",
            True,
        ),
        (
            "io.sentry.Hub",
            "androidx.app.ActivityThread",
            True,
        ),
        (
            "io.sentry.Hub",
            "kotlinn.str",
            False,
        ),
        (
            "io.sentry.Hub",
            "dalvik.system.ApplicationRuntime",
            True,
        ),
        (
            "io.sentr.Hub",
            "java.lang.reflect.Method",
            False,
        ),
        (
            "io.sentry.Hub",
            "jav.lang.reflect.Method",
            False,
        ),
    ],
)
@decorators
def test_sdk_crash_is_reported_with_android_paths(
    mock_sdk_crash_reporter: MagicMock,
    mock_random: MagicMock,
    store_event: Callable[..., Event],
    configs: Sequence[SDKCrashDetectionConfig],
    sdk_frame_module: str,
    system_frame_module: str,
    detected: bool,
) -> None:
    event = store_event(
        data=get_crash_event(
            sdk_frame_module=sdk_frame_module, system_frame_module=system_frame_module
        )
    )

    configs[1].organization_allowlist = [event.project.organization_id]

    sdk_crash_detection.detect_sdk_crash(event=event, configs=configs)

    if detected:
        assert mock_sdk_crash_reporter.report.call_count == 1
        reported_event_data = mock_sdk_crash_reporter.report.call_args.args[0]

        stripped_frames = get_path(
            reported_event_data, "exception", "values", -1, "stacktrace", "frames"
        )

        assert len(stripped_frames) == 5

        system_frame1 = stripped_frames[0]
        assert system_frame1["function"] == "main"
        assert system_frame1["module"] == "android.app.ActivityThread"
        assert system_frame1["filename"] == "ActivityThread.java"
        assert system_frame1["abs_path"] == "ActivityThread.java"
        assert system_frame1["in_app"] is False

        sdk_frame = stripped_frames[3]
        assert sdk_frame["function"] == "captureMessage"
        assert sdk_frame["module"] == sdk_frame_module
        assert sdk_frame["filename"] == "Hub.java"
        assert "abs_path" not in sdk_frame
        assert sdk_frame["in_app"] is True

        system_frame2 = stripped_frames[4]
        assert system_frame2["function"] == "invoke"
        assert system_frame2["module"] == system_frame_module
        assert system_frame2["filename"] == "Method.java"
        assert system_frame2["in_app"] is False

    else:
        assert mock_sdk_crash_reporter.report.call_count == 0


@pytest.mark.parametrize(
    ["apex_frame_function", "apex_frame_package", "system_frame_package", "detected"],
    [
        (
            "pthread_getcpuclockid",
            "/apex/com.android.runtime/lib64/bionic/libc.so",
            "/apex/com.android.art/lib64/libart.so",
            True,
        ),
        (
            "__pthread_getcpuclockid",
            "/apex/com.android.runtime/lib64/bionic/libc.so",
            "/apex/com.android.art/lib64/libart.so",
            True,
        ),
        (
            "pthread_getcpuclockid(void*)",
            "/apex/com.android.runtime/lib64/bionic/libc.so",
            "/apex/com.android.art/lib64/libart.so",
            True,
        ),
        (
            "pthread_getcpuclocki",
            "/apex/com.android.runtime/lib64/bionic/libc.so",
            "/apex/com.android.art/lib64/libart.so",
            False,
        ),
        (
            "pthread_getcpuclockid",
            "/apex/com.android.runtime/lib64/bionic/libc.s",
            "/apex/com.android.art/lib64/libart.so",
            False,
        ),
        (
            "art::Trace::StopTracing",
            "/apex/com.android.art/lib64/libart.so",
            "/apex/com.android.art/lib64/bionic/libc.so",
            True,
        ),
        (
            "art::Trace::StopTracing_",
            "/apex/com.android.art/lib64/libart.so",
            "/apex/com.android.art/lib64/bionic/libc.so",
            True,
        ),
        (
            "art::Trace::StopTracing_",
            "/apex/com.android.art/lib64/libart.s",
            "/apex/com.android.art/lib64/bionic/libc.so",
            False,
        ),
        (
            "art::Thread::DumpState",
            "/apex/com.android.art/lib64/libart.so",
            "/apex/com.android.art/lib64/bionic/libc.so",
            True,
        ),
        (
            "_art::Thread::DumpState",
            "/apex/com.android.art/lib64/libart.so",
            "/apex/com.android.art/lib64/bionic/libc.so",
            True,
        ),
        (
            "_art::Thread::DumpState",
            "/apex/com.android.art/lib64/libar.so",
            "/apex/com.android.art/lib64/bionic/libc.so",
            False,
        ),
    ],
)
@decorators
def test_sdk_crash_is_reported_for_android_runtime_tracer_crashes(
    mock_sdk_crash_reporter: MagicMock,
    mock_random: MagicMock,
    store_event: Callable[..., Event],
    configs: Sequence[SDKCrashDetectionConfig],
    apex_frame_function: str,
    apex_frame_package: str,
    system_frame_package: str,
    detected: bool,
) -> None:
    event = store_event(
        data=get_apex_crash_event(
            apex_frame_function=apex_frame_function,
            apex_frame_package=apex_frame_package,
            system_frame_package=system_frame_package,
        )
    )

    configs[1].organization_allowlist = [event.project.organization_id]

    sdk_crash_detection.detect_sdk_crash(event=event, configs=configs)

    if detected:
        assert mock_sdk_crash_reporter.report.call_count == 1
        reported_event_data = mock_sdk_crash_reporter.report.call_args.args[0]

        stripped_frames = get_path(
            reported_event_data, "exception", "values", -1, "stacktrace", "frames"
        )

        assert len(stripped_frames) == 4

        system_frame1 = stripped_frames[0]
        assert system_frame1["function"] == "__pthread_start"
        assert system_frame1["raw_function"] == "__pthread_start(void*)"
        assert system_frame1["symbol"] == "_ZL15__pthread_startPv"
        assert system_frame1["package"] == "/apex/com.android.runtime/lib/bionic/libc.so"
        assert system_frame1["in_app"] is False

        apex_frame = stripped_frames[2]
        assert apex_frame["function"] == apex_frame_function
        assert apex_frame["symbol"] == apex_frame_function
        assert apex_frame["package"] == apex_frame_package
        assert apex_frame["in_app"] is True

        system_frame2 = stripped_frames[3]
        assert system_frame2["function"] == "invoke"
        assert system_frame2["package"] == system_frame_package
        assert system_frame2["in_app"] is False

    else:
        assert mock_sdk_crash_reporter.report.call_count == 0


@decorators
def test_beta_sdk_version_detected(
    mock_sdk_crash_reporter: MagicMock,
    mock_random: MagicMock,
    store_event: Callable[..., Event],
    configs: Sequence[SDKCrashDetectionConfig],
) -> None:
    event_data = get_crash_event()
    set_path(event_data, "sdk", "version", value="7.0.1-beta.0")
    event = store_event(data=event_data)

    configs[1].organization_allowlist = [event.project.organization_id]

    sdk_crash_detection.detect_sdk_crash(
        event=event,
        configs=configs,
    )

    assert mock_sdk_crash_reporter.report.call_count == 1


@decorators
def test_too_low_min_sdk_version_not_detected(
    mock_sdk_crash_reporter: MagicMock,
    mock_random: MagicMock,
    store_event: Callable[..., Event],
    configs: Sequence[SDKCrashDetectionConfig],
) -> None:
    event_data = get_crash_event()
    set_path(event_data, "sdk", "version", value="6.9.9")
    event = store_event(data=event_data)

    configs[1].organization_allowlist = [event.project.organization_id]

    sdk_crash_detection.detect_sdk_crash(
        event=event,
        configs=configs,
    )

    assert mock_sdk_crash_reporter.report.call_count == 0


@decorators
def test_native_sdk_version_detected(
    mock_sdk_crash_reporter: MagicMock,
    mock_random: MagicMock,
    store_event: Callable[..., Event],
    configs: Sequence[SDKCrashDetectionConfig],
) -> None:
    event_data = get_crash_event()
    set_path(event_data, "sdk", "version", value="0.6.0")
    set_path(event_data, "sdk", "name", value="sentry.native.android")
    event = store_event(data=event_data)

    configs[1].organization_allowlist = [event.project.organization_id]

    sdk_crash_detection.detect_sdk_crash(
        event=event,
        configs=configs,
    )

    assert mock_sdk_crash_reporter.report.call_count == 1


@decorators
def test_native_sdk_version_too_low_not_detected(
    mock_sdk_crash_reporter: MagicMock,
    mock_random: MagicMock,
    store_event: Callable[..., Event],
    configs: Sequence[SDKCrashDetectionConfig],
) -> None:
    event_data = get_crash_event()
    set_path(event_data, "sdk", "version", value="0.5.9")
    set_path(event_data, "sdk", "name", value="sentry.native.android")
    event = store_event(data=event_data)

    configs[1].organization_allowlist = [event.project.organization_id]

    sdk_crash_detection.detect_sdk_crash(
        event=event,
        configs=configs,
    )

    assert mock_sdk_crash_reporter.report.call_count == 0


@decorators
def test_anr_detected(
    mock_sdk_crash_reporter: MagicMock,
    mock_random: MagicMock,
    store_event: Callable[..., Event],
    configs: Sequence[SDKCrashDetectionConfig],
) -> None:
    event_data = get_crash_event(
        exception={
            "values": [
                get_exception(
                    frames=get_frames(
                        sdk_frame_module="io.sentry.Hub",
                        system_frame_module="java.lang.reflect.Method",
                    ),
                    mechanism={"type": "ANR", "handled": True},
                ),
            ]
        }
    )

    event = store_event(data=event_data)

    configs[1].organization_allowlist = [event.project.organization_id]

    sdk_crash_detection.detect_sdk_crash(
        event=event,
        configs=configs,
    )

    assert mock_sdk_crash_reporter.report.call_count == 1


@decorators
def test_appexitinfo_detected(
    mock_sdk_crash_reporter: MagicMock,
    mock_random: MagicMock,
    store_event: Callable[..., Event],
    configs: Sequence[SDKCrashDetectionConfig],
) -> None:
    event_data = get_crash_event(
        exception={
            "values": [
                get_exception(
                    frames=get_frames(
                        sdk_frame_module="io.sentry.Hub",
                        system_frame_module="java.lang.reflect.Method",
                    ),
                    mechanism={"type": "AppExitInfo"},
                ),
            ]
        }
    )

    event = store_event(data=event_data)

    configs[1].organization_allowlist = [event.project.organization_id]

    sdk_crash_detection.detect_sdk_crash(
        event=event,
        configs=configs,
    )

    assert mock_sdk_crash_reporter.report.call_count == 1


def _java_detector(configs: Sequence[SDKCrashDetectionConfig]) -> SDKCrashDetector:
    java_config = next(config for config in configs if config.sdk_name == SdkName.Java)
    return SDKCrashDetector(config=java_config)


def _pass_through_frames(
    sdk_module: str, sdk_function: str, system_module: str, system_function: str
) -> list[dict[str, Any]]:
    return [
        {"function": "onCreate", "module": "com.example.app.MainActivity", "in_app": True},
        {"function": sdk_function, "module": sdk_module, "in_app": False},
        {"function": system_function, "module": system_module, "in_app": False},
    ]


@pytest.mark.parametrize(
    ["sdk_module", "sdk_function", "system_module", "system_function"],
    [
        (
            "io.sentry.android.core.SentryInitProvider",
            "attachInfo",
            "android.content.ContentProvider",
            "attachInfo",
        ),
        (
            "io.sentry.android.core.SentryPerformanceProvider",
            "attachInfo",
            "android.content.ContentProvider",
            "attachInfo",
        ),
        (
            "io.sentry.android.replay.util.FixedWindowCallback",
            "dispatchTouchEvent",
            "com.android.internal.policy.DecorView",
            "dispatchTouchEvent",
        ),
        (
            "io.sentry.android.sqlite.SentrySupportSQLiteDatabase",
            "endTransaction",
            "androidx.sqlite.db.framework.FrameworkSQLiteDatabase",
            "endTransaction",
        ),
        (
            "io.sentry.android.core.MainLooperHandler",
            "post",
            "android.os.Handler",
            "post",
        ),
    ],
)
@django_db_all
def test_pass_through_sdk_frames_not_detected(
    configs: Sequence[SDKCrashDetectionConfig],
    sdk_module: str,
    sdk_function: str,
    system_module: str,
    system_function: str,
) -> None:
    frames = _pass_through_frames(sdk_module, sdk_function, system_module, system_function)

    assert _java_detector(configs).is_sdk_crash(frames) is False


@pytest.mark.parametrize(
    ["sdk_module", "sdk_function", "system_module", "system_function"],
    [
        (
            "io.sentry.android.core.internal.gestures.SentryWindowCallback",
            "dispatchTouchEvent",
            "androidx.appcompat.view.WindowCallbackWrapper",
            "dispatchTouchEvent",
        ),
        (
            "io.sentry.android.core.internal.gestures.SentryWindowCallback",
            "dispatchTouchEvent",
            "android.view.MotionEvent",
            "recycle",
        ),
        (
            "io.sentry.android.replay.gestures.GestureRecorder$SentryReplayGestureRecorder",
            "dispatchTouchEvent",
            "com.android.internal.policy.DecorView",
            "dispatchTouchEvent",
        ),
        (
            "io.sentry.android.sqlite.SentrySupportSQLiteOpenHelper",
            "create",
            "androidx.sqlite.db.framework.FrameworkSQLiteOpenHelperFactory",
            "create",
        ),
        (
            "io.sentry.android.sqlite.SentrySupportSQLiteOpenHelper$Companion",
            "create",
            "androidx.sqlite.db.framework.FrameworkSQLiteOpenHelperFactory",
            "create",
        ),
        (
            "io.sentry.android.sqlite.SentrySupportSQLiteOpenHelper",
            "getSentryWritableDatabase",
            "kotlin.SynchronizedLazyImpl",
            "getValue",
        ),
        (
            "io.sentry.android.sqlite.SentrySupportSQLiteOpenHelper",
            "getReadableDatabase",
            "kotlin.SynchronizedLazyImpl",
            "getValue",
        ),
        (
            "io.sentry.android.sqlite.SentrySupportSQLiteOpenHelper$sentryWritableDatabase$2",
            "invoke",
            "androidx.sqlite.db.framework.FrameworkSQLiteOpenHelper",
            "getWritableDatabase",
        ),
        *(
            (
                "io.sentry.android.core.SentryLogcatAdapter",
                log_function,
                "android.util.Log",
                log_function,
            )
            for log_function in ("v", "d", "i", "w", "e", "wtf")
        ),
    ],
)
@django_db_all
def test_delegate_call_sdk_frames_tagged_as_delegate_call(
    configs: Sequence[SDKCrashDetectionConfig],
    sdk_module: str,
    sdk_function: str,
    system_module: str,
    system_function: str,
) -> None:
    frames = _pass_through_frames(sdk_module, sdk_function, system_module, system_function)
    detector = _java_detector(configs)

    assert detector.is_sdk_crash(frames) is True
    assert detector.get_sdk_crash_tag(frames) == "delegate-call"


@django_db_all
def test_sdk_frame_called_by_delegate_call_frame_not_tagged(
    configs: Sequence[SDKCrashDetectionConfig],
) -> None:
    frames = [
        {"function": "main", "module": "android.app.ActivityThread", "in_app": False},
        {
            "function": "dispatchTouchEvent",
            "module": "io.sentry.android.core.internal.gestures.SentryWindowCallback",
            "in_app": False,
        },
        {
            "function": "handleTouchEvent",
            "module": "io.sentry.android.core.internal.gestures.SentryWindowCallback",
            "in_app": False,
        },
    ]
    detector = _java_detector(configs)

    assert detector.is_sdk_crash(frames) is True
    assert detector.get_sdk_crash_tag(frames) is None


@decorators
def test_delegate_call_sdk_crash_is_reported_with_tag(
    mock_sdk_crash_reporter: MagicMock,
    mock_random: MagicMock,
    store_event: Callable[..., Event],
    configs: Sequence[SDKCrashDetectionConfig],
) -> None:
    frames = [
        {"function": "main", "module": "android.app.ActivityThread"},
        {
            "function": "dispatchTouchEvent",
            "module": "io.sentry.android.core.internal.gestures.SentryWindowCallback",
        },
        {"function": "dispatchTouchEvent", "module": "com.android.internal.policy.DecorView"},
    ]
    event = store_event(data=get_crash_event_with_frames(frames))
    configs[1].organization_allowlist = [event.project.organization_id]

    sdk_crash_detection.detect_sdk_crash(event=event, configs=configs)

    assert mock_sdk_crash_reporter.report.call_count == 1
    reported_event_data = mock_sdk_crash_reporter.report.call_args.args[0]
    assert reported_event_data["tags"] == [("sdk_crash_type", "delegate-call")]


@decorators
def test_sdk_crash_is_reported_without_sdk_crash_tag(
    mock_sdk_crash_reporter: MagicMock,
    mock_random: MagicMock,
    store_event: Callable[..., Event],
    configs: Sequence[SDKCrashDetectionConfig],
) -> None:
    event = store_event(data=get_crash_event())
    configs[1].organization_allowlist = [event.project.organization_id]

    sdk_crash_detection.detect_sdk_crash(event=event, configs=configs)

    assert mock_sdk_crash_reporter.report.call_count == 1
    reported_event_data = mock_sdk_crash_reporter.report.call_args.args[0]
    assert "tags" not in reported_event_data


@pytest.mark.parametrize(
    ["sdk_module", "sdk_function"],
    [
        ("io.sentry.android.core.SentryLogcatAdapter", "addAsBreadcrumb"),
        ("io.sentry.android.core.SentryLogcatAdapter", "addAsLog"),
        ("io.sentry.android.core.SentryInitProvider", "onCreate"),
        ("io.sentry.android.core.internal.gestures.SentryWindowCallback", "handleTouchEvent"),
        ("io.sentry.android.sqlite.SentrySupportSQLiteDatabase", "query"),
    ],
)
@django_db_all
def test_non_pass_through_sdk_frames_detected(
    configs: Sequence[SDKCrashDetectionConfig], sdk_module: str, sdk_function: str
) -> None:
    frames = _pass_through_frames(sdk_module, sdk_function, "java.lang.String", "length")

    assert _java_detector(configs).is_sdk_crash(frames) is True


@django_db_all
def test_sdk_frame_called_by_pass_through_frame_detected(
    configs: Sequence[SDKCrashDetectionConfig],
) -> None:
    frames = [
        {"function": "main", "module": "android.app.ActivityThread", "in_app": False},
        {
            "function": "attachInfo",
            "module": "io.sentry.android.core.SentryInitProvider",
            "in_app": False,
        },
        {"function": "attachInfo", "module": "android.content.ContentProvider", "in_app": False},
        {
            "function": "onCreate",
            "module": "io.sentry.android.core.SentryInitProvider",
            "in_app": False,
        },
        {"function": "init", "module": "io.sentry.android.core.SentryAndroid", "in_app": False},
    ]

    assert _java_detector(configs).is_sdk_crash(frames) is True
