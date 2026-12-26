from __future__ import annotations

import zipfile
from collections.abc import Iterator
from io import BytesIO
from os.path import join
from typing import Any, cast
from unittest import mock
from unittest.mock import patch
from uuid import UUID

import msgpack
import pytest
import requests
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from sentry.constants import DataCategory
from sentry.lang.javascript.processing import _handles_frame as is_valid_javascript_frame
from sentry.lang.native.symbolicator import FrameOrder
from sentry.models.eventerror import EventErrorType
from sentry.models.files.file import File
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.models.projectsdk import EventType, ProjectSDK
from sentry.models.release import Release
from sentry.models.releasefile import ReleaseFile
from sentry.models.team import Team
from sentry.profiles.task import (
    UnknownProfileTypeException,
    _calculate_profile_duration_ms,
    _deobfuscate,
    _deobfuscate_using_symbolicator,
    _normalize,
    _prepare_frames_from_profile,
    _process_symbolicator_results_for_sample,
    _set_frames_platform,
    _symbolicate_profile,
    determine_profile_type,
    get_debug_file_id,
    process_profile_from_kafka,
    process_profile_task,
)
from sentry.profiles.utils import Profile, apply_stack_trace_rules_to_profile
from sentry.signals import first_profile_received
from sentry.testutils.cases import TransactionTestCase
from sentry.testutils.factories import Factories, get_fixture_path
from sentry.testutils.helpers import Feature, override_options
from sentry.testutils.objectstore import debug_files_test_both_backends
from sentry.testutils.pytest.fixtures import django_db_all
from sentry.testutils.skips import requires_symbolicator
from sentry.testutils.thread_leaks.pytest import thread_leak_allowlist
from sentry.users.models.user import User
from sentry.utils import json
from sentry.utils.outcomes import Outcome

PROFILES_FIXTURES_PATH = get_fixture_path("profiles")

PROGUARD_UUID = "6dc7fdb0-d2fb-4c8e-9d6b-bb1aa98929b1"
PROGUARD_SOURCE = b"""\
# compiler: R8
# compiler_version: 2.0.74
# min_api: 16
# pg_map_id: 5b46fdc
# common_typos_disable
# {"id":"com.android.tools.r8.mapping","version":"1.0"}
org.slf4j.helpers.Util$ClassContextSecurityManager -> org.a.b.g$a:
    65:65:void <init>() -> <init>
    67:67:java.lang.Class[] getClassContext() -> a
    69:69:java.lang.Class[] getExtraClassContext() -> a
    65:65:void <init>(org.slf4j.helpers.Util$1) -> <init>
"""
PROGUARD_INLINE_UUID = "d748e578-b3d1-5be5-b0e5-a42e8c9bf8e0"
PROGUARD_INLINE_SOURCE = b"""\
# compiler: R8
# compiler_version: 2.0.74
# min_api: 16
# pg_map_id: 5b46fdc
# common_typos_disable
# {"id":"com.android.tools.r8.mapping","version":"1.0"}
$r8$backportedMethods$utility$Objects$2$equals -> a:
    boolean equals(java.lang.Object,java.lang.Object) -> a
$r8$twr$utility -> b:
    void $closeResource(java.lang.Throwable,java.lang.Object) -> a
android.support.v4.app.RemoteActionCompatParcelizer -> android.support.v4.app.RemoteActionCompatParcelizer:
    1:1:void <init>():11:11 -> <init>
io.sentry.sample.-$$Lambda$r3Avcbztes2hicEObh02jjhQqd4 -> e.a.c.a:
    io.sentry.sample.MainActivity f$0 -> b
io.sentry.sample.MainActivity -> io.sentry.sample.MainActivity:
    1:1:void <init>():15:15 -> <init>
    1:1:boolean onCreateOptionsMenu(android.view.Menu):60:60 -> onCreateOptionsMenu
    1:1:boolean onOptionsItemSelected(android.view.MenuItem):69:69 -> onOptionsItemSelected
    2:2:boolean onOptionsItemSelected(android.view.MenuItem):76:76 -> onOptionsItemSelected
    1:1:void bar():54:54 -> t
    1:1:void foo():44 -> t
    1:1:void onClickHandler(android.view.View):40 -> t
"""
PROGUARD_BUG_UUID = "071207ac-b491-4a74-957c-2c94fd9594f2"
PROGUARD_BUG_SOURCE = b"x"


def load_profile(name: str) -> dict[str, Any]:
    path = join(PROFILES_FIXTURES_PATH, name)
    with open(path) as f:
        profile = json.loads(f.read())
    if not isinstance(profile, dict):
        raise TypeError("Profile fixture is not a JSON object")
    return profile


@pytest.fixture
def owner() -> User:
    return Factories.create_user()


@pytest.fixture
def organization(owner: User) -> Organization:
    return Factories.create_organization(owner=owner)


@pytest.fixture
def team(organization: Organization, owner: User) -> Team:
    team = Factories.create_team(organization=organization)
    Factories.create_team_membership(team=team, user=owner)
    return team


@pytest.fixture
def project(organization: Organization, team: Team) -> Project:
    return Factories.create_project(organization=organization, teams=[team])


@pytest.fixture
def ios_profile() -> dict[str, Any]:
    return load_profile("valid_ios_profile.json")


@pytest.fixture
def android_profile() -> dict[str, Any]:
    return load_profile("valid_android_profile.json")


@pytest.fixture
def sample_v1_profile() -> dict[str, Any]:
    profile = json.loads(
        """{
  "event_id": "41fed0925670468bb0457f61a74688ec",
  "version": "1",
  "os": {
    "name": "iOS",
    "version": "16.0",
    "build_number": "19H253"
  },
  "device": {
    "architecture": "arm64e",
    "is_emulator": false,
    "locale": "en_US",
    "manufacturer": "Apple",
    "model": "iPhone14,3"
  },
  "timestamp": "2022-09-01T09:45:00.000Z",
  "profile": {
    "samples": [
      {
        "stack_id": 0,
        "thread_id": "1",
        "queue_address": "0x0000000102adc700",
        "elapsed_since_start_ns": "10500500"
      },
      {
        "stack_id": 1,
        "thread_id": "1",
        "queue_address": "0x0000000102adc700",
        "elapsed_since_start_ns": "20500500"
      },
      {
        "stack_id": 0,
        "thread_id": "1",
        "queue_address": "0x0000000102adc700",
        "elapsed_since_start_ns": "30500500"
      },
      {
        "stack_id": 1,
        "thread_id": "1",
        "queue_address": "0x0000000102adc700",
        "elapsed_since_start_ns": "35500500"
      }
    ],
    "stacks": [[0], [1]],
    "frames": [
      {"instruction_addr": "0xa722447ffffffffc"},
      {"instruction_addr": "0x442e4b81f5031e58"}
    ],
    "thread_metadata": {
      "1": {"priority": 31},
      "2": {}
    },
    "queue_metadata": {
      "0x0000000102adc700": {"label": "com.apple.main-thread"},
      "0x000000016d8fb180": {"label": "com.apple.network.connections"}
    }
  },
  "release": "0.1 (199)",
  "platform": "cocoa",
  "debug_meta": {
    "images": [
      {
        "debug_id": "32420279-25E2-34E6-8BC7-8A006A8F2425",
        "image_addr": "0x000000010258c000",
        "code_file": "/private/var/containers/Bundle/Application/C3511752-DD67-4FE8-9DA2-ACE18ADFAA61/TrendingMovies.app/TrendingMovies",
        "type": "macho",
        "image_size": 1720320,
        "image_vmaddr": "0x0000000100000000"
      }
    ]
  },
  "transaction": {
      "name": "example_ios_movies_sources.MoviesViewController",
      "trace_id": "4b25bc58f14243d8b208d1e22a054164",
      "id": "30976f2ddbe04ac9b6bffe6e35d4710c",
      "active_thread_id": "259",
      "relative_start_ns": "500500",
      "relative_end_ns": "50500500"
  },
  "client_sdk": {
    "name": "sentry.python",
    "version": "2.24.1"
  }
}"""
    )
    if not isinstance(profile, dict):
        raise TypeError("Profile fixture is not a JSON object")
    return profile


@pytest.fixture
def sample_v1_profile_without_transaction_timestamps(
    sample_v1_profile: dict[str, Any],
) -> dict[str, Any]:
    for key in {"relative_start_ns", "relative_end_ns"}:
        del sample_v1_profile["transaction"][key]
    return sample_v1_profile


def generate_sample_v2_profile() -> dict[str, Any]:
    profile = json.loads(
        """{
  "event_id": "41fed0925670468bb0457f61a74688ec",
  "version": "2",
  "profile": {
    "samples": [
      {
        "stack_id": 0,
        "thread_id": "1",
        "timestamp": 1710958503.629
      },
      {
        "stack_id": 1,
        "thread_id": "1",
        "timestamp": 1710958504.629
      },
      {
        "stack_id": 0,
        "thread_id": "1",
        "timestamp": 1710958505.629
      },
      {
        "stack_id": 1,
        "thread_id": "1",
        "timestamp": 1710958506.629
      }
    ],
    "stacks": [[0], [1]],
    "frames": [
      {"instruction_addr": "0xa722447ffffffffc"},
      {"instruction_addr": "0x442e4b81f5031e58"}
    ],
    "thread_metadata": {
      "1": {"priority": 31},
      "2": {}
    }
  },
  "release": "0.1 (199)",
  "platform": "cocoa",
  "debug_meta": {
    "images": [
      {
        "debug_id": "32420279-25E2-34E6-8BC7-8A006A8F2425",
        "image_addr": "0x000000010258c000",
        "code_file": "/private/var/containers/Bundle/Application/C3511752-DD67-4FE8-9DA2-ACE18ADFAA61/TrendingMovies.app/TrendingMovies",
        "type": "macho",
        "image_size": 1720320,
        "image_vmaddr": "0x0000000100000000"
      }
    ]
  },
  "client_sdk": {
    "name": "sentry.python",
    "version": "2.24.1"
  }
}"""
    )
    if not isinstance(profile, dict):
        raise TypeError("Profile fixture is not a JSON object")
    return profile


@pytest.fixture
def sample_v2_profile() -> dict[str, Any]:
    return generate_sample_v2_profile()


@pytest.fixture
def sample_v2_profile_long() -> dict[str, Any]:
    profile = generate_sample_v2_profile()
    samples = profile["profile"]["samples"]
    samples[len(samples) - 1]["timestamp"] += 300
    return profile


@pytest.fixture
def sample_v2_profile_samples_not_sorted() -> dict[str, Any]:
    profile = generate_sample_v2_profile()
    profile["profile"]["samples"][0]["timestamp"] += 300
    return profile


@django_db_all
def test_normalize_sample_v1_profile(
    organization: Organization, sample_v1_profile: dict[str, Any]
) -> None:
    sample_v1_profile["transaction_tags"] = {"device.class": "1"}

    _normalize(profile=sample_v1_profile, organization=organization)

    assert sample_v1_profile.get("os", {}).get("build_number")
    assert sample_v1_profile.get("device", {}).get("classification")
    assert sample_v1_profile["device"]["classification"] == "low"


@django_db_all
def test_normalize_ios_profile(organization: Organization, ios_profile: dict[str, Any]) -> None:
    ios_profile["transaction_tags"] = {"device.class": "1"}

    _normalize(profile=ios_profile, organization=organization)
    for k in ["device_os_build_number", "device_classification"]:
        assert k in ios_profile

    assert ios_profile["device_classification"] == "low"


@django_db_all
def test_normalize_android_profile(
    organization: Organization, android_profile: dict[str, Any]
) -> None:
    android_profile["transaction_tags"] = {"device.class": "1"}

    _normalize(profile=android_profile, organization=organization)
    for k in ["android_api_level", "device_classification"]:
        assert k in android_profile

    assert isinstance(android_profile["android_api_level"], int)
    assert android_profile["device_classification"] == "low"


@pytest.mark.parametrize(
    ("sdk_fields", "flag_enabled"),
    [
        ({}, True),
        ({"client_sdk": {"name": "sentry.java.android"}}, True),
        ({"client_sdk": {"name": "sentry.java.android.flutter"}}, False),
    ],
)
def test_android_chunk_skips_native_symbolication(
    sdk_fields: dict[str, Any],
    flag_enabled: bool,
) -> None:
    image = {"type": "elf", "debug_id": "826cae05-e1ab-71dc-7a39-bd9582570933"}
    profile: dict[str, Any] = {
        "version": "2",
        "platform": "android",
        "chunk_id": "c" * 32,
        **sdk_fields,
        "debug_meta": {"images": [image]},
        "profile": {"frames": [{"platform": "native", "instruction_addr": "0x100"}]},
    }

    with (
        Feature({"projects:profiling-flutter-android-native-symbolication": flag_enabled}),
        patch(
            "sentry.profiles.task.run_symbolicate", return_value=([image], [], False)
        ) as symbolicate,
    ):
        assert _symbolicate_profile(profile, mock.Mock(spec=Project))
        symbolicate.assert_not_called()


def test_flutter_android_chunk_symbolicates_native_frames_in_mixed_stacks_by_default() -> None:
    image = {"type": "elf", "debug_id": "826cae05-e1ab-71dc-7a39-bd9582570933"}
    mapping = {"type": "proguard", "uuid": PROGUARD_UUID}
    java = {"platform": "java", "function": "obfuscatedMethod"}
    control = {"platform": "native", "function": "mixNativeTiles", "instruction_addr": "0x200"}
    profile: dict[str, Any] = {
        "platform": "android",
        "client_sdk": {"name": "sentry.java.android.flutter"},
        "version": "2",
        "debug_meta": {"images": [image, mapping]},
        "profile": {
            "frames": [java, {"platform": "native", "instruction_addr": "0x100"}, control],
            "stacks": [[1, 0, 2], [0, 1]],
        },
    }

    with patch("sentry.profiles.task.run_symbolicate") as symbolicate:
        symbolicate.return_value = (
            [image],
            [
                {
                    "frames": [
                        {"original_index": 0, "status": "symbolicated", "function": "inner"},
                        {"original_index": 0, "status": "symbolicated", "function": "outer"},
                        {"original_index": 1, "status": "missing"},
                    ]
                }
            ],
            True,
        )
        assert _symbolicate_profile(profile, mock.Mock(spec=Project))
        symbolicate.assert_called_once()
        sent = symbolicate.call_args.kwargs
        assert sent["platform"] == "native"
        assert sent["frame_order"] == FrameOrder.callee_first
        assert sent["modules"] == [image]
        assert [f["instruction_addr"] for f in sent["stacktraces"][0]["frames"]] == [
            "0x100",
            "0x200",
        ]
        assert all(f["adjust_instruction_addr"] is False for f in sent["stacktraces"][0]["frames"])

    frames = profile["profile"]["frames"]
    assert [[frames[i]["function"] for i in stack] for stack in profile["profile"]["stacks"]] == [
        ["inner", "outer", "obfuscatedMethod", "mixNativeTiles"],
        ["obfuscatedMethod", "inner", "outer"],
    ]
    assert java in frames
    assert get_debug_file_id(profile) == UUID(PROGUARD_UUID).hex


@Feature("projects:profiling-flutter-android-native-symbolication")
def test_flutter_android_chunk_deobfuscates_jvm_frames_after_native_connection_error() -> None:
    image = {"type": "elf", "debug_id": "826cae05-e1ab-71dc-7a39-bd9582570933"}
    mapping = {"type": "proguard", "uuid": PROGUARD_UUID}
    native = {"platform": "native", "instruction_addr": "0x100"}
    profile: dict[str, Any] = {
        "platform": "android",
        "client_sdk": {"name": "sentry.java.android.flutter"},
        "version": "2",
        "chunk_id": "c" * 32,
        "debug_meta": {"images": [image, mapping]},
        "profile": {
            "frames": [native.copy(), {"platform": "java", "function": "a"}],
            "stacks": [[0, 1]],
        },
    }
    project = mock.Mock(spec=Project)
    with (
        patch("sentry.profiles.task.Symbolicator") as client,
        patch("sentry.profiles.task._track_failed_outcome") as failed_outcome,
    ):
        client.return_value.process_payload.side_effect = requests.ConnectionError()
        client.return_value.process_jvm.return_value = {
            "status": "completed",
            "stacktraces": [{"frames": [{"index": 1, "module": "Main", "function": "onClick"}]}],
        }
        assert _symbolicate_profile(profile, project)
        _deobfuscate(profile, project)
        failed_outcome.assert_not_called()

    assert profile["symbolicator_error"]["type"] == EventErrorType.NATIVE_INTERNAL_FAILURE
    assert profile["debug_meta"]["images"] == [image, mapping]
    assert profile["profile"]["stacks"] == [[0, 1]]
    assert profile["profile"]["frames"][0] == native
    assert profile["profile"]["frames"][1]["function"] == "onClick"


@Feature("projects:profiling-flutter-android-native-symbolication")
def test_flutter_android_chunk_discards_partial_native_merge() -> None:
    image = {"type": "elf", "debug_id": "826cae05-e1ab-71dc-7a39-bd9582570933"}
    mapping = {"type": "proguard", "uuid": PROGUARD_UUID}
    native = {"platform": "native", "instruction_addr": "0x100"}
    java = {"platform": "java", "function": "a"}
    profile: dict[str, Any] = {
        "platform": "android",
        "client_sdk": {"name": "sentry.java.android.flutter"},
        "version": "2",
        "chunk_id": "c" * 32,
        "debug_meta": {"images": [image.copy(), mapping]},
        "profile": {"frames": [native.copy(), java.copy()], "stacks": [[0, 1]]},
    }

    merge_error = ValueError("native result processing failed")

    def fail_after_merge(
        working_profile: Profile, stacktraces: list[Any], frames_sent: set[int], platform: str
    ) -> None:
        _process_symbolicator_results_for_sample(
            working_profile, stacktraces, frames_sent, platform
        )
        raise merge_error

    project = mock.Mock(spec=Project)
    with (
        patch("sentry.profiles.task.Symbolicator") as client,
        patch("sentry.profiles.task._process_symbolicator_results_for_sample", fail_after_merge),
        patch("sentry.profiles.task.sentry_sdk.capture_exception") as capture_exception,
        patch("sentry.profiles.task._track_failed_outcome") as failed_outcome,
    ):
        client.return_value.process_payload.return_value = {
            "status": "completed",
            "modules": [{**image, "debug_status": "found"}],
            "stacktraces": [
                {
                    "frames": [
                        {"original_index": 0, "status": "symbolicated", "function": "inner"},
                        {"original_index": 0, "status": "symbolicated", "function": "outer"},
                    ]
                }
            ],
        }
        client.return_value.process_jvm.return_value = {
            "status": "completed",
            "stacktraces": [{"frames": [{"index": 1, "module": "Main", "function": "onClick"}]}],
        }
        assert _symbolicate_profile(profile, project)
        capture_exception.assert_called_once_with(merge_error)
        assert profile["profile"] == {"frames": [native, java], "stacks": [[0, 1]]}
        assert profile["debug_meta"]["images"] == [image, mapping]
        assert profile["symbolicator_error"]["type"] == EventErrorType.NATIVE_INTERNAL_FAILURE
        _deobfuscate(profile, project)
        failed_outcome.assert_not_called()
    assert profile["profile"]["frames"][1]["function"] == "onClick"


def test_process_symbolicator_results_for_sample() -> None:
    profile: dict[str, Any] = {
        "version": 1,
        "platform": "rust",
        "profile": {
            "frames": [
                {
                    "instruction_addr": "0x55bd050e168d",
                    "lang": "rust",
                    "sym_addr": "0x55bd050e1590",
                },
                {
                    "instruction_addr": "0x89bf050e178a",
                    "lang": "rust",
                    "sym_addr": "0x95bc050e2530",
                },
                {
                    "instruction_addr": "0x88ad050d167e",
                    "lang": "rust",
                    "sym_addr": "0x29cd050a1642",
                },
            ],
            "samples": [
                {"stack_id": 0},
                # a second sample with the same stack id, the stack should
                # not be processed a second time
                {"stack_id": 0},
            ],
            "stacks": [
                [0, 1, 2],
            ],
        },
    }

    # returned from symbolicator
    stacktraces = [
        {
            "frames": [
                {
                    "instruction_addr": "0x72ba053e168c",
                    "lang": "rust",
                    "function": "C_inline_1",
                    "original_index": 0,
                },
                {
                    "instruction_addr": "0x55bd050e168d",
                    "lang": "rust",
                    "function": "C",
                    "sym_addr": "0x55bd050e1590",
                    "original_index": 0,
                },
                {
                    "instruction_addr": "0x89bf050e178a",
                    "lang": "rust",
                    "function": "B",
                    "sym_addr": "0x95bc050e2530",
                    "original_index": 1,
                },
                {
                    "instruction_addr": "0x68fd050d127b",
                    "lang": "rust",
                    "function": "A_inline_1",
                    "original_index": 2,
                },
                {
                    "instruction_addr": "0x29ce061d168a",
                    "lang": "rust",
                    "function": "A_inline_2",
                    "original_index": 2,
                },
                {
                    "instruction_addr": "0x88ad050d167e",
                    "lang": "rust",
                    "function": "A",
                    "sym_addr": "0x29cd050a1642",
                    "original_index": 2,
                },
            ],
        },
    ]

    _process_symbolicator_results_for_sample(
        profile,
        stacktraces,
        set(range(len(profile["profile"]["frames"]))),
        profile["platform"],
    )

    assert profile["profile"]["stacks"] == [[0, 1, 2, 3, 4, 5]]


@pytest.mark.parametrize("sdk_frame", [{"in_app": True}, {"in_app": False}, {}])
@pytest.mark.parametrize("frames_sent", [set(), {0}])
def test_cocoa_profile_preserves_in_app(sdk_frame: dict[str, Any], frames_sent: set[int]) -> None:
    profile: Profile = {
        "version": "2",
        "platform": "cocoa",
        "profile": {
            "frames": [{"instruction_addr": "0x1000", **sdk_frame}],
            "stacks": [[0]],
        },
    }
    stacktraces = [
        {
            "frames": [
                {
                    "instruction_addr": "0x1000",
                    "function": "inline_function",
                    "original_index": 0,
                },
                {
                    "instruction_addr": "0x1000",
                    "function": "caller",
                    "original_index": 0,
                },
            ]
        }
    ]

    _process_symbolicator_results_for_sample(profile, stacktraces, frames_sent, "cocoa")

    frames = profile["profile"]["frames"]
    assert [frame.get("in_app") for frame in frames] == [
        sdk_frame.get("in_app"),
        sdk_frame.get("in_app"),
    ]
    assert [frame["function"] for frame in frames] == ["inline_function", "caller"]
    assert profile["profile"]["stacks"] == [[0, 1]]


def test_cocoa_profile_preserves_in_app_for_selected_frames() -> None:
    profile: Profile = {
        "version": "2",
        "platform": "javascript",
        "profile": {
            "frames": [
                {"function": "javascript_function", "platform": "javascript", "in_app": False},
                {"instruction_addr": "0x1000", "platform": "cocoa", "in_app": True},
            ],
            "stacks": [[1]],
        },
    }
    stacktraces = [
        {
            "frames": [
                {
                    "instruction_addr": "0x1000",
                    "function": "inline_function",
                    "original_index": 0,
                },
                {
                    "instruction_addr": "0x1000",
                    "function": "caller",
                    "original_index": 0,
                },
            ]
        }
    ]

    _process_symbolicator_results_for_sample(profile, stacktraces, {1}, "cocoa")

    frames = profile["profile"]["frames"]
    assert [frame.get("in_app") for frame in frames] == [False, True, True]
    assert [frame["function"] for frame in frames] == [
        "javascript_function",
        "inline_function",
        "caller",
    ]


@pytest.mark.parametrize(
    ("rules", "expected_in_app"),
    [("", [True, False, True, True]), ("stack.package:app* -app", [False, False, False, False])],
)
def test_cocoa_profile_preserves_in_app_for_duplicated_leaf(
    rules: str, expected_in_app: list[bool]
) -> None:
    profile: Profile = {
        "version": "2",
        "platform": "cocoa",
        "debug_meta": {"images": []},
        "profile": {
            "frames": [
                {"instruction_addr": "0x1000", "in_app": True},
                {"instruction_addr": "0x2000", "in_app": False},
            ],
            "stacks": [[0, 1]],
        },
    }
    _, _, frames_sent = _prepare_frames_from_profile(profile, "cocoa")
    stacktraces = [
        {
            "frames": [
                {"function": "caller", "package": "app", "original_index": 0},
                {"function": "system", "package": "system", "original_index": 1},
                {"function": "inline_function", "package": "app", "original_index": 2},
                {"function": "caller", "package": "app", "original_index": 2},
            ]
        }
    ]

    _process_symbolicator_results_for_sample(profile, stacktraces, frames_sent, "cocoa")
    apply_stack_trace_rules_to_profile(profile, rules)

    frames = profile["profile"]["frames"]
    assert [frame.get("in_app") for frame in frames] == expected_in_app
    assert profile["profile"]["stacks"] == [[2, 3, 1]]
    assert [frames[index]["function"] for index in profile["profile"]["stacks"][0]] == [
        "inline_function",
        "caller",
        "system",
    ]


def test_process_symbolicator_results_for_sample_js() -> None:
    profile: dict[str, Any] = {
        "version": 1,
        "platform": "javascript",
        "profile": {
            "frames": [
                {
                    "function": "functionA",
                    "abs_path": "/root/functionA.js",
                },
                {
                    "function": "functionB",
                    "abs_path": "/root/functionB.js",
                },
                {
                    "function": "functionC",
                    "abs_path": "/root/functionC.js",
                },
                # frame not valid for symbolication
                {
                    "function": "functionD",
                },
            ],
            "samples": [
                {"stack_id": 0},
                # a second sample with the same stack id, the stack should
                # not be processed a second time
                {"stack_id": 0},
            ],
            "stacks": [
                [0, 1, 2, 3],
            ],
        },
    }

    # returned from symbolicator
    stacktraces = [
        {
            "frames": [
                {
                    "function": "functionA",
                    "abs_path": "/root/functionA.js",
                    "original_index": 0,
                },
                {
                    "function": "functionB",
                    "abs_path": "/root/functionB.js",
                    "original_index": 1,
                },
                {
                    "function": "functionC",
                    "abs_path": "/root/functionC.js",
                    "original_index": 2,
                },
            ],
        },
    ]

    frames_sent = [
        idx
        for idx, frame in enumerate(profile["profile"]["frames"])
        if is_valid_javascript_frame(frame, profile)
    ]

    _process_symbolicator_results_for_sample(
        profile, stacktraces, set(frames_sent), profile["platform"]
    )

    assert profile["profile"]["stacks"] == [[0, 1, 2, 3]]


@django_db_all
def test_decode_signature(project: Project, android_profile: dict[str, Any]) -> None:
    android_profile.update(
        {
            "project_id": project.id,
            "profile": {
                "methods": [
                    {
                        "abs_path": None,
                        "class_name": "org.a.b.g$a",
                        "name": "a",
                        "signature": "()V",
                        "source_file": None,
                        "source_line": 67,
                    },
                    {
                        "abs_path": None,
                        "class_name": "org.a.b.g$a",
                        "name": "a",
                        "signature": "()Z",
                        "source_file": None,
                        "source_line": 69,
                    },
                ],
            },
        }
    )
    _deobfuscate(android_profile, project)
    frames = android_profile["profile"]["methods"]

    assert frames[0]["signature"] == "()"
    assert frames[1]["signature"] == "(): boolean"


def test_get_debug_file_id() -> None:
    # android trace formats (legacy and android-trace chunks) carry a
    # top-level build_id
    assert (
        get_debug_file_id(
            {
                "platform": "android",
                "build_id": PROGUARD_UUID,
                "profile": {"methods": []},
            }
        )
        == UUID(PROGUARD_UUID).hex
    )
    assert (
        get_debug_file_id({"platform": "android", "profile": {"methods": []}, "build_id": ""})
        is None
    )
    assert (
        get_debug_file_id(
            {"platform": "android", "profile": {"methods": []}, "build_id": "not-a-uuid"}
        )
        is None
    )

    # sample v2 chunks reference the proguard mapping via debug_meta instead
    sample_v2: dict[str, Any] = {
        "version": "2",
        "platform": "android",
        "profile": {"frames": [], "stacks": [], "samples": []},
        "debug_meta": {
            "images": [
                {"type": "jvm", "debug_id": "2bc44057-58ce-496b-a2fe-dd63254c921a"},
                {"type": "proguard", "uuid": PROGUARD_UUID},
            ]
        },
    }
    assert get_debug_file_id(sample_v2) == UUID(PROGUARD_UUID).hex

    # a top-level build_id is not part of the sample v2 schema and is ignored
    assert (
        get_debug_file_id(
            {
                "version": "2",
                "platform": "android",
                "profile": {"frames": [], "stacks": [], "samples": []},
                "build_id": PROGUARD_UUID,
            }
        )
        is None
    )
    assert (
        get_debug_file_id(
            {
                "version": "2",
                "platform": "android",
                "profile": {"frames": [], "stacks": [], "samples": []},
                "debug_meta": {"images": [{"type": "proguard"}]},
            }
        )
        is None
    )
    assert (
        get_debug_file_id(
            {
                "version": "2",
                "platform": "android",
                "profile": {"frames": [], "stacks": [], "samples": []},
            }
        )
        is None
    )


def test_determine_profile_type() -> None:
    assert determine_profile_type({"version": "1"}) == EventType.PROFILE
    assert determine_profile_type({"version": "2"}) == EventType.PROFILE_CHUNK

    # legacy android trace: a profiler_id marks a continuous profiling chunk,
    # otherwise it is a (transaction-based) profile.
    assert (
        determine_profile_type(
            {"version": "2.android-trace", "platform": "android", "profiler_id": "abc"}
        )
        == EventType.PROFILE_CHUNK
    )
    assert (
        determine_profile_type({"version": "2.android-trace", "platform": "android"})
        == EventType.PROFILE
    )
    # fallback path: the trace format is detected from the profile structure,
    # even when a (faulty) sample version is set
    assert (
        determine_profile_type({"platform": "android", "profile": {"methods": []}})
        == EventType.PROFILE
    )
    assert (
        determine_profile_type(
            {
                "version": "2",
                "platform": "android",
                "profiler_id": "abc",
                "profile": {"methods": []},
            }
        )
        == EventType.PROFILE_CHUNK
    )

    with pytest.raises(UnknownProfileTypeException):
        determine_profile_type({"platform": "cocoa"})


@django_db_all
@pytest.mark.parametrize(
    "profile, duration_ms",
    [
        ("sample_v1_profile", 50),
        ("sample_v2_profile", 3000),
        ("android_profile", 2020),
        ("sample_v1_profile_without_transaction_timestamps", 25),
        ("sample_v2_profile_long", 66000),
        ("sample_v2_profile_samples_not_sorted", 66000),
    ],
)
def test_calculate_profile_duration(
    profile: str, duration_ms: int, request: pytest.FixtureRequest
) -> None:
    assert _calculate_profile_duration_ms(request.getfixturevalue(profile)) == duration_ms


def test_calculate_profile_duration_faulty_version(android_profile: dict[str, Any]) -> None:
    # android trace profiles may arrive with a wrongly set sample version;
    # the duration must still be calculated from the trace format
    android_profile["version"] = "2"
    assert _calculate_profile_duration_ms(android_profile) == 2020


@pytest.mark.django_db(transaction=True)
@thread_leak_allowlist(reason="django dev server", issue=97036)
@debug_files_test_both_backends
class DeobfuscationViaSymbolicator(TransactionTestCase):
    @pytest.fixture(autouse=True)
    def initialize(self, set_sentry_option: Any, live_server: Any) -> Iterator[None]:
        with set_sentry_option("system.url-prefix", live_server.url):
            # Run test case
            yield

    def upload_proguard_mapping(self, uuid: str, mapping_file_content: bytes) -> Any:
        url = reverse(
            "sentry-api-0-dsym-files",
            kwargs={
                "organization_id_or_slug": self.project.organization.slug,
                "project_id_or_slug": self.project.slug,
            },
        )

        self.login_as(user=self.user)

        out = BytesIO()
        f = zipfile.ZipFile(out, "w")
        f.writestr("proguard/%s.txt" % uuid, mapping_file_content)
        f.writestr("ignored-file.txt", b"This is just some stuff")
        f.close()

        response = self.client.post(
            url,
            {
                "file": SimpleUploadedFile(
                    "symbols.zip", out.getvalue(), content_type="application/zip"
                )
            },
            format="multipart",
        )

        assert response.status_code == 201, response.content
        assert len(response.json()) == 1

    @requires_symbolicator
    def test_basic_resolving(self) -> None:
        self.upload_proguard_mapping(PROGUARD_UUID, PROGUARD_SOURCE)
        android_profile = load_profile("valid_android_profile.json")
        android_profile.update(
            {
                "project_id": self.project.id,
                "build_id": PROGUARD_UUID,
                "event_id": android_profile["profile_id"],
                "profile": {
                    "methods": [
                        {
                            "class_name": "org.a.b.g$a",
                            "name": "a",
                            "signature": "()V",
                            "source_file": "Something.java",
                            "source_line": 67,
                        },
                        {
                            "class_name": "org.a.b.g$a",
                            "name": "a",
                            "signature": "()Z",
                            "source_file": "Else.java",
                            "source_line": 69,
                        },
                    ],
                },
            }
        )

        _deobfuscate_using_symbolicator(
            self.project,
            android_profile,
            PROGUARD_UUID,
        )

        assert android_profile["profile"]["methods"] == [
            {
                "data": {"deobfuscation_status": "deobfuscated"},
                "name": "getClassContext",
                "class_name": "org.slf4j.helpers.Util$ClassContextSecurityManager",
                "signature": "()",
                "source_file": "Util.java",
                "source_line": 67,
            },
            {
                "data": {"deobfuscation_status": "deobfuscated"},
                "name": "getExtraClassContext",
                "class_name": "org.slf4j.helpers.Util$ClassContextSecurityManager",
                "signature": "(): boolean",
                "source_file": "Util.java",
                "source_line": 69,
            },
        ]

    @requires_symbolicator
    def test_inline_resolving(self) -> None:
        self.upload_proguard_mapping(PROGUARD_INLINE_UUID, PROGUARD_INLINE_SOURCE)
        android_profile = load_profile("valid_android_profile.json")
        android_profile.update(
            {
                "project_id": self.project.id,
                "build_id": PROGUARD_INLINE_UUID,
                "event_id": android_profile["profile_id"],
                "profile": {
                    "methods": [
                        {
                            "class_name": "e.a.c.a",
                            "name": "onClick",
                            "signature": "()V",
                            "source_file": None,
                            "source_line": 2,
                        },
                        {
                            "class_name": "io.sentry.sample.MainActivity",
                            "name": "t",
                            "signature": "()V",
                            "source_file": "MainActivity.java",
                            "source_line": 1,
                        },
                    ],
                },
            }
        )

        _deobfuscate_using_symbolicator(
            self.project,
            android_profile,
            PROGUARD_INLINE_UUID,
        )

        assert android_profile["profile"]["methods"] == [
            {
                "class_name": "io.sentry.sample.-$$Lambda$r3Avcbztes2hicEObh02jjhQqd4",
                "data": {
                    "deobfuscation_status": "deobfuscated",
                },
                "name": "onClick",
                "signature": "()",
                "source_file": "-.java",
                "source_line": 2,
            },
            {
                "class_name": "io.sentry.sample.MainActivity",
                "data": {
                    "deobfuscation_status": "deobfuscated",
                },
                "inline_frames": [
                    {
                        "class_name": "io.sentry.sample.MainActivity",
                        "data": {
                            "deobfuscation_status": "deobfuscated",
                        },
                        "name": "onClickHandler",
                        "signature": "()",
                        "source_file": "MainActivity.java",
                        "source_line": 40,
                    },
                    {
                        "class_name": "io.sentry.sample.MainActivity",
                        "data": {
                            "deobfuscation_status": "deobfuscated",
                        },
                        "name": "foo",
                        "signature": "()",
                        "source_file": "MainActivity.java",
                        "source_line": 44,
                    },
                    {
                        "class_name": "io.sentry.sample.MainActivity",
                        "data": {
                            "deobfuscation_status": "deobfuscated",
                        },
                        "name": "bar",
                        "signature": "()",
                        "source_file": "MainActivity.java",
                        "source_line": 54,
                    },
                ],
                "name": "onClickHandler",
                "signature": "()",
                "source_file": "MainActivity.java",
                "source_line": 40,
            },
        ]

    @requires_symbolicator
    def test_basic_resolving_sample_v2(self) -> None:
        self.upload_proguard_mapping(PROGUARD_UUID, PROGUARD_SOURCE)
        profile: dict[str, Any] = {
            "version": "2",
            "platform": "android",
            "project_id": self.project.id,
            "event_id": "a" * 32,
            "build_id": PROGUARD_UUID,
            "profile": {
                "frames": [
                    {"function": "a", "module": "org.a.b.g$a", "signature": "()V", "lineno": 67},
                    {"function": "a", "module": "org.a.b.g$a", "signature": "()Z", "lineno": 69},
                    # a non-JVM frame must survive deobfuscation untouched
                    {"function": "memcpy", "platform": "native"},
                ],
                "stacks": [[0, 1, 2], [2, 1, 0]],
            },
        }

        _deobfuscate_using_symbolicator(self.project, profile, PROGUARD_UUID)

        assert profile["profile"]["frames"] == [
            {
                "module": "org.slf4j.helpers.Util$ClassContextSecurityManager",
                "function": "getClassContext",
                "data": {"deobfuscation_status": "deobfuscated"},
                "signature": "()",
                "filename": "Util.java",
                "lineno": 67,
            },
            {
                "module": "org.slf4j.helpers.Util$ClassContextSecurityManager",
                "function": "getExtraClassContext",
                "data": {"deobfuscation_status": "deobfuscated"},
                "signature": "(): boolean",
                "filename": "Util.java",
                "lineno": 69,
            },
            {"function": "memcpy", "platform": "native"},
        ]
        # no inlines, so the frame count is unchanged and stacks are untouched
        assert profile["profile"]["stacks"] == [[0, 1, 2], [2, 1, 0]]

    @requires_symbolicator
    def test_inline_resolving_sample_v2(self) -> None:
        self.upload_proguard_mapping(PROGUARD_INLINE_UUID, PROGUARD_INLINE_SOURCE)
        profile: dict[str, Any] = {
            "version": "2",
            "platform": "android",
            "project_id": self.project.id,
            "event_id": "b" * 32,
            "build_id": PROGUARD_INLINE_UUID,
            "profile": {
                "frames": [
                    {"function": "onClick", "module": "e.a.c.a", "signature": "()V", "lineno": 2},
                    # this frame expands into 3 inline frames
                    {
                        "function": "t",
                        "module": "io.sentry.sample.MainActivity",
                        "signature": "()V",
                        "lineno": 1,
                    },
                    # a non-JVM frame must survive and be re-indexed
                    {"function": "memcpy", "platform": "native"},
                ],
                "stacks": [[0, 1, 2]],
            },
        }

        _deobfuscate_using_symbolicator(self.project, profile, PROGUARD_INLINE_UUID)

        assert profile["profile"]["frames"] == [
            {
                "module": "io.sentry.sample.-$$Lambda$r3Avcbztes2hicEObh02jjhQqd4",
                "function": "onClick",
                "data": {"deobfuscation_status": "deobfuscated"},
                "signature": "()",
                "filename": "-.java",
                "lineno": 2,
            },
            {
                "module": "io.sentry.sample.MainActivity",
                "function": "onClickHandler",
                "data": {"deobfuscation_status": "deobfuscated"},
                "signature": "()",
                "filename": "MainActivity.java",
                "lineno": 40,
            },
            {
                "module": "io.sentry.sample.MainActivity",
                "function": "foo",
                "data": {"deobfuscation_status": "deobfuscated"},
                "signature": "()",
                "filename": "MainActivity.java",
                "lineno": 44,
            },
            {
                "module": "io.sentry.sample.MainActivity",
                "function": "bar",
                "data": {"deobfuscation_status": "deobfuscated"},
                "signature": "()",
                "filename": "MainActivity.java",
                "lineno": 54,
            },
            {"function": "memcpy", "platform": "native"},
        ]
        # frame index 1 expanded into new indices [1, 2, 3]; the native frame
        # (old index 2) shifts to new index 4.
        assert profile["profile"]["stacks"] == [[0, 1, 2, 3, 4]]

    @requires_symbolicator
    def test_process_profile_task_deobfuscates_sample_v2(self) -> None:
        # Plain Android skips native symbolication. The profile task calls the real JVM
        # Symbolicator and normalizes its result. Storage, outcomes, and the SDK gate are stubbed.
        self.upload_proguard_mapping(PROGUARD_UUID, PROGUARD_SOURCE)
        native_frame = {"function": "memcpy", "platform": "native", "instruction_addr": "0x1100"}
        profile: dict[str, Any] = {
            "version": "2",
            "platform": "android",
            "organization_id": self.project.organization_id,
            "project_id": self.project.id,
            "event_id": "a" * 32,
            "debug_meta": {
                "images": [
                    {"type": "proguard", "uuid": PROGUARD_UUID},
                    {
                        "type": "elf",
                        "debug_id": "826cae05-e1ab-71dc-7a39-bd9582570933",
                        "image_addr": "0x1000",
                        "image_size": 4096,
                    },
                ]
            },
            "client_sdk": {"name": "sentry.java.android", "version": "8.0.0"},
            "profile": {
                "frames": [
                    {"function": "a", "module": "org.a.b.g$a", "signature": "()V", "lineno": 67},
                    {"function": "a", "module": "org.a.b.g$a", "signature": "()Z", "lineno": 69},
                    # a non-JVM frame must survive the whole pipeline untouched
                    native_frame.copy(),
                ],
                "stacks": [[0, 1, 2], [2, 1, 0]],
                "samples": [
                    {"stack_id": 0, "thread_id": "1", "timestamp": 1710958503.629},
                    {"stack_id": 1, "thread_id": "1", "timestamp": 1710958504.629},
                ],
                "thread_metadata": {"1": {"priority": 31}},
            },
        }

        with (
            patch("sentry.profiles.task.run_symbolicate") as native_symbolicate,
            patch("sentry.profiles.task._process_vroomrs_profile", return_value=True),
            patch("sentry.profiles.task._track_outcome"),
            patch("sentry.profiles.task._track_duration_outcome"),
            patch("sentry.profiles.task._is_deprecated", return_value=False),
        ):
            process_profile_task(profile=profile)

        native_symbolicate.assert_not_called()
        assert profile["deobfuscated"] is True
        # JVM frames are deobfuscated and pick up the profile platform via
        # _set_frames_platform; the native frame keeps its own platform.
        assert profile["profile"]["frames"] == [
            {
                "module": "org.slf4j.helpers.Util$ClassContextSecurityManager",
                "function": "getClassContext",
                "data": {"deobfuscation_status": "deobfuscated"},
                "signature": "()",
                "filename": "Util.java",
                "lineno": 67,
                "platform": "android",
            },
            {
                "module": "org.slf4j.helpers.Util$ClassContextSecurityManager",
                "function": "getExtraClassContext",
                "data": {"deobfuscation_status": "deobfuscated"},
                "signature": "(): boolean",
                "filename": "Util.java",
                "lineno": 69,
                "platform": "android",
            },
            native_frame,
        ]
        # no inlines, so stack indices are unchanged
        assert profile["profile"]["stacks"] == [[0, 1, 2], [2, 1, 0]]

    @requires_symbolicator
    def test_error_on_resolving(self) -> None:
        self.upload_proguard_mapping(PROGUARD_BUG_UUID, PROGUARD_BUG_SOURCE)
        android_profile = load_profile("valid_android_profile.json")
        android_profile.update(
            {
                "build_id": PROGUARD_BUG_UUID,
                "project_id": self.project.id,
                "profile": {
                    "methods": [
                        {
                            "name": "a",
                            "abs_path": None,
                            "class_name": "org.a.b.g$a",
                            "source_file": None,
                            "source_line": 67,
                        },
                        {
                            "name": "a",
                            "abs_path": None,
                            "class_name": "org.a.b.g$a",
                            "source_file": None,
                            "source_line": 69,
                        },
                    ],
                },
            }
        )

        project = Project.objects.get_from_cache(id=android_profile["project_id"])
        obfuscated_frames = android_profile["profile"]["methods"].copy()
        _deobfuscate(android_profile, project)

        assert android_profile["profile"]["methods"] == obfuscated_frames

    @requires_symbolicator
    def test_js_symbolication_set_symbolicated_field(self) -> None:
        release = Release.objects.create(
            organization_id=self.project.organization_id, version="nodeprof123"
        )
        release.add_project(self.project)

        for file in ["embedded.js", "embedded.js.map"]:
            with open(get_fixture_path(f"profiles/{file}"), "rb") as f:
                f1 = File.objects.create(
                    name=file,
                    type="release.file",
                    headers={},
                )
                f1.putfile(f)

            ReleaseFile.objects.create(
                name=f"http://example.com/{f1.name}",
                release_id=release.id,
                organization_id=self.project.organization_id,
                file=f1,
            )

        js_profile = load_profile("valid_js_profile.json")
        js_profile.update(
            {
                "project_id": self.project.id,
                "event_id": js_profile["profile_id"],
                "release": release.version,
                "debug_meta": {"images": []},
            }
        )

        _symbolicate_profile(js_profile, self.project)
        assert js_profile["profile"]["frames"][0].get("data", {}).get("symbolicated", False)


def test_set_frames_platform_sample() -> None:
    js_prof: Profile = {
        "version": "1",
        "platform": "javascript",
        "profile": {
            "frames": [
                {"function": "a"},
                {"function": "b", "platform": "cocoa"},
                {"function": "c"},
            ]
        },
    }
    _set_frames_platform(js_prof)

    platforms = [f["platform"] for f in js_prof["profile"]["frames"]]
    assert platforms == ["javascript", "cocoa", "javascript"]


def test_set_frames_platform_android() -> None:
    android_prof: Profile = {
        "platform": "android",
        "profile": {
            "methods": [
                {"name": "a"},
                {"name": "b"},
            ]
        },
    }
    _set_frames_platform(android_prof)

    platforms = [m["platform"] for m in android_prof["profile"]["methods"]]
    assert platforms == ["android", "android"]


@patch("sentry.profiles.task._track_outcome")
@patch("sentry.profiles.task._track_duration_outcome")
@patch("sentry.profiles.task._symbolicate_profile")
@patch("sentry.profiles.task._deobfuscate_profile")
@patch("sentry.profiles.task._process_vroomrs_profile")
@django_db_all
@pytest.mark.parametrize(
    "profile",
    ["sample_v1_profile", "sample_v2_profile"],
)
def test_process_profile_task_should_emit_profile_duration_outcome(
    _process_vroomrs_profile: mock.MagicMock,
    _deobfuscate_profile: mock.MagicMock,
    _symbolicate_profile: mock.MagicMock,
    _track_duration_outcome: mock.MagicMock,
    _track_outcome: mock.MagicMock,
    profile: str | dict[str, Any],
    organization: Any,
    project: Project,
    request: pytest.FixtureRequest,
) -> None:
    _process_vroomrs_profile.return_value = True
    _deobfuscate_profile.return_value = True
    _symbolicate_profile.return_value = True

    profile = cast("dict[str, Any]", request.getfixturevalue(cast("str", profile)))
    profile["organization_id"] = organization.id
    profile["project_id"] = project.id

    process_profile_task(profile=profile)

    assert _track_duration_outcome.call_count == 1

    if "profiler_id" not in profile:
        assert _track_outcome.call_count == 1
        _track_outcome.assert_called_with(
            profile=profile,
            project=project,
            categories=[DataCategory.PROFILE, DataCategory.PROFILE_INDEXED],
            outcome=Outcome.ACCEPTED,
        )
    else:
        assert _track_outcome.call_count == 0


@patch("sentry.quotas.backend.should_emit_profile_duration_outcome")
@patch("sentry.profiles.task._track_outcome")
@patch("sentry.profiles.task._track_duration_outcome")
@patch("sentry.profiles.task._symbolicate_profile")
@patch("sentry.profiles.task._deobfuscate_profile")
@patch("sentry.profiles.task._process_vroomrs_profile")
@django_db_all
@pytest.mark.parametrize(
    "profile",
    ["sample_v1_profile", "sample_v2_profile"],
)
def test_process_profile_task_should_not_emit_profile_duration_outcome(
    _process_vroomrs_profile: mock.MagicMock,
    _deobfuscate_profile: mock.MagicMock,
    _symbolicate_profile: mock.MagicMock,
    _track_duration_outcome: mock.MagicMock,
    _track_outcome: mock.MagicMock,
    should_emit_profile_duration_outcome: mock.MagicMock,
    profile: str | dict[str, Any],
    organization: Any,
    project: Project,
    request: pytest.FixtureRequest,
) -> None:
    _process_vroomrs_profile.return_value = True
    _deobfuscate_profile.return_value = True
    _symbolicate_profile.return_value = True
    should_emit_profile_duration_outcome.return_value = False

    profile = cast("dict[str, Any]", request.getfixturevalue(cast("str", profile)))
    profile["organization_id"] = organization.id
    profile["project_id"] = project.id

    process_profile_task(profile=profile)

    assert _track_duration_outcome.call_count == 0
    assert should_emit_profile_duration_outcome.call_count == 1
    should_emit_profile_duration_outcome.assert_called_with(
        organization=organization, profile=profile
    )

    if "profiler_id" not in profile:
        assert _track_outcome.call_count == 1
        _track_outcome.assert_called_with(
            profile=profile,
            project=project,
            categories=[DataCategory.PROFILE, DataCategory.PROFILE_INDEXED],
            outcome=Outcome.ACCEPTED,
        )

    else:
        assert _track_outcome.call_count == 0


@patch("sentry.profiles.task._process_vroomrs_profile")
@patch("sentry.profiles.task._symbolicate_profile")
@patch("sentry.models.projectsdk.get_sdk_index")
@pytest.mark.parametrize(
    ["profile", "event_type"],
    [
        ("sample_v1_profile", EventType.PROFILE),
        ("sample_v2_profile", EventType.PROFILE_CHUNK),
    ],
)
@django_db_all
def test_track_latest_sdk(
    get_sdk_index: mock.MagicMock,
    _symbolicate_profile: mock.MagicMock,
    _process_vroomrs_profile: mock.MagicMock,
    profile: str | dict[str, Any],
    event_type: EventType,
    organization: Any,
    project: Project,
    request: pytest.FixtureRequest,
) -> None:
    _process_vroomrs_profile.return_value = True
    _symbolicate_profile.return_value = True
    get_sdk_index.return_value = {
        "sentry.python": {},
    }

    profile = cast("dict[str, Any]", request.getfixturevalue(cast("str", profile)))
    profile["organization_id"] = organization.id
    profile["project_id"] = project.id

    process_profile_task(profile=profile)

    assert (
        ProjectSDK.objects.get(
            project=project,
            event_type=event_type.value,
            sdk_name="sentry.python",
            sdk_version="2.24.1",
        )
        is not None
    )


@patch("sentry.profiles.task._process_vroomrs_profile")
@patch("sentry.profiles.task._symbolicate_profile")
@patch("sentry.models.projectsdk.get_sdk_index")
@pytest.mark.parametrize(
    ["platform", "sdk_name"],
    [
        ("python", "sentry.python"),
        ("cocoa", "sentry.cocoa"),
        ("node", "sentry.javascript.node"),
    ],
)
@django_db_all
def test_unknown_sdk(
    get_sdk_index: mock.MagicMock,
    _symbolicate_profile: mock.MagicMock,
    _process_vroomrs_profile: mock.MagicMock,
    platform: str,
    sdk_name: str,
    organization: Any,
    project: Project,
    request: pytest.FixtureRequest,
) -> None:
    _process_vroomrs_profile.return_value = True
    _symbolicate_profile.return_value = True
    get_sdk_index.return_value = {
        sdk_name: {},
    }

    profile = request.getfixturevalue("sample_v2_profile")
    profile["organization_id"] = organization.id
    profile["project_id"] = project.id
    profile["platform"] = platform
    del profile["client_sdk"]

    process_profile_task(profile=profile)

    assert (
        ProjectSDK.objects.get(
            project=project,
            event_type=EventType.PROFILE_CHUNK.value,
            sdk_name=sdk_name,
            sdk_version="0.0.0",
        )
        is not None
    )


@patch("sentry.profiles.task._process_vroomrs_profile")
@patch("sentry.profiles.task._symbolicate_profile")
@patch("sentry.models.projectsdk.get_sdk_index")
@django_db_all
def test_track_latest_sdk_with_payload(
    get_sdk_index: Any,
    _symbolicate_profile: Any,
    _process_vroomrs_profile: Any,
    organization: Organization,
    project: Project,
    request: Any,
) -> None:
    _process_vroomrs_profile.return_value = True
    _symbolicate_profile.return_value = True
    get_sdk_index.return_value = {
        "sentry.python": {},
    }
    profile = request.getfixturevalue("sample_v1_profile")
    profile["organization_id"] = organization.id
    profile["project_id"] = project.id

    kafka_payload = {
        "organization_id": organization.id,
        "project_id": project.id,
        "received": "2024-01-02T03:04:05",
        "payload": json.dumps(profile),
    }

    payload = msgpack.packb(kafka_payload)

    process_profile_task(payload=payload)

    assert (
        ProjectSDK.objects.get(
            project=project,
            event_type=EventType.PROFILE.value,
            sdk_name="sentry.python",
            sdk_version="2.24.1",
        )
        is not None
    )


@patch("sentry.profiles.task._symbolicate_profile")
@patch("sentry.profiles.task._process_vroomrs_profile")
@django_db_all
def test_process_profile_task_tracks_chunk_attachments(
    _process_vroomrs_profile: Any,
    _symbolicate_profile: Any,
    organization: Organization,
    project: Project,
    request: Any,
) -> None:
    from sentry.models.profilechunkattachment import ProfileChunkAttachment

    _process_vroomrs_profile.return_value = True
    _symbolicate_profile.return_value = True

    profiler_id = "abfecec9b81a401fa26705dc595814ba"
    chunk_id = "11111111111111111111111111111111"

    profile = request.getfixturevalue("sample_v2_profile")
    profile["organization_id"] = organization.id
    profile["project_id"] = project.id
    profile["profiler_id"] = profiler_id
    profile["chunk_id"] = chunk_id

    kafka_payload = {
        "organization_id": organization.id,
        "project_id": project.id,
        "received": "2024-01-02T03:04:05",
        "retention_days": 90,
        "payload": json.dumps(profile),
        "attachments": [
            {
                "name": "trace.perfetto",
                "content_type": "application/x-perfetto",
                "stored_id": "objectstore-key-1",
            }
        ],
    }
    payload = msgpack.packb(kafka_payload)

    with Feature({"organizations:continuous-profiling-perfetto": True}):
        # Process twice to confirm reprocessing the same chunk message does not
        # create duplicate rows (deduped by the unique constraint).
        process_profile_task(payload=payload)
        process_profile_task(payload=payload)

    attachments = list(
        ProfileChunkAttachment.objects.filter(
            project_id=project.id, profiler_id=profiler_id, chunk_id=chunk_id
        )
    )
    assert len(attachments) == 1
    assert attachments[0].name == "trace.perfetto"
    assert attachments[0].content_type == "application/x-perfetto"
    assert attachments[0].stored_id == "objectstore-key-1"


@patch("sentry.profiles.task._symbolicate_profile")
@patch("sentry.profiles.task._process_vroomrs_profile")
@django_db_all
def test_process_profile_task_skips_attachments_without_feature(
    _process_vroomrs_profile: Any,
    _symbolicate_profile: Any,
    organization: Organization,
    project: Project,
    request: Any,
) -> None:
    from sentry.models.profilechunkattachment import ProfileChunkAttachment

    _process_vroomrs_profile.return_value = True
    _symbolicate_profile.return_value = True

    profiler_id = "abfecec9b81a401fa26705dc595814ba"
    chunk_id = "22222222222222222222222222222222"

    profile = request.getfixturevalue("sample_v2_profile")
    profile["organization_id"] = organization.id
    profile["project_id"] = project.id
    profile["profiler_id"] = profiler_id
    profile["chunk_id"] = chunk_id

    kafka_payload = {
        "organization_id": organization.id,
        "project_id": project.id,
        "received": "2024-01-02T03:04:05",
        "payload": json.dumps(profile),
        "attachments": [
            {
                "name": "trace.perfetto",
                "content_type": "application/x-perfetto",
                "stored_id": "objectstore-key-2",
            }
        ],
    }
    payload = msgpack.packb(kafka_payload)

    process_profile_task(payload=payload)

    assert not ProfileChunkAttachment.objects.filter(
        project_id=project.id, profiler_id=profiler_id, chunk_id=chunk_id
    ).exists()


@patch("sentry.profiles.task._symbolicate_profile")
@patch("sentry.profiles.task._track_outcome")
@patch("sentry.profiles.task._process_vroomrs_profile")
@django_db_all
@pytest.mark.parametrize(
    ["profile", "category", "sdk_version", "dropped"],
    [
        pytest.param("sample_v1_profile", DataCategory.PROFILE, "2.23.0", False),
        pytest.param("sample_v2_profile", DataCategory.PROFILE_CHUNK, "2.23.0", True),
        pytest.param("sample_v2_profile", DataCategory.PROFILE_CHUNK, "2.24.0", False),
        pytest.param("sample_v2_profile", DataCategory.PROFILE_CHUNK, "2.24.1", False),
    ],
)
def test_deprecated_sdks(
    _process_vroomrs_profile: mock.MagicMock,
    _track_outcome: mock.MagicMock,
    _symbolicate_profile: mock.MagicMock,
    profile: str | dict[str, Any],
    category: DataCategory,
    sdk_version: str,
    dropped: bool,
    organization: Any,
    project: Project,
    request: pytest.FixtureRequest,
) -> None:
    profile = cast("dict[str, Any]", request.getfixturevalue(cast("str", profile)))
    profile["organization_id"] = organization.id
    profile["project_id"] = project.id
    profile["client_sdk"] = {
        "name": "sentry.python",
        "version": sdk_version,
    }
    _symbolicate_profile.return_value = True

    with override_options(
        {
            "sdk-deprecation.profile-chunk.python": "2.24.1",
            "sdk-deprecation.profile-chunk.python.hard": "2.24.0",
        }
    ):
        process_profile_task(profile=profile)

    if dropped:
        _process_vroomrs_profile.assert_not_called()
        _track_outcome.assert_called_with(
            profile=profile,
            project=project,
            outcome=Outcome.FILTERED,
            categories=[category],
            reason="deprecated sdk",
        )
    else:
        _process_vroomrs_profile.assert_called()


@patch("sentry.profiles.task._symbolicate_profile")
@patch("sentry.profiles.task._track_outcome")
@patch("sentry.profiles.task._process_vroomrs_profile")
@django_db_all
@pytest.mark.parametrize(
    ["profile", "category", "sdk_version", "dropped"],
    [
        pytest.param("sample_v1_profile", DataCategory.PROFILE, "2.23.0", True),
        pytest.param("sample_v2_profile", DataCategory.PROFILE_CHUNK, "2.23.0", True),
        pytest.param("sample_v2_profile", DataCategory.PROFILE_CHUNK, "2.24.0", False),
        pytest.param("sample_v2_profile", DataCategory.PROFILE_CHUNK, "2.24.1", False),
    ],
)
def test_rejected_sdks(
    _process_vroomrs_profile: mock.MagicMock,
    _track_outcome: mock.MagicMock,
    _symbolicate_profile: mock.MagicMock,
    profile: str | dict[str, Any],
    category: DataCategory,
    sdk_version: str,
    dropped: bool,
    organization: Any,
    project: Project,
    request: pytest.FixtureRequest,
) -> None:
    profile = cast("dict[str, Any]", request.getfixturevalue(cast("str", profile)))
    profile["organization_id"] = organization.id
    profile["project_id"] = project.id
    profile["client_sdk"] = {
        "name": "sentry.cocoa",
        "version": sdk_version,
    }
    _symbolicate_profile.return_value = True

    with Feature("organizations:profiling-reject-sdks"):
        with override_options(
            {
                "sdk-deprecation.profile-chunk.cocoa": "2.24.1",
                "sdk-deprecation.profile-chunk.cocoa.hard": "2.24.0",
                "sdk-deprecation.profile-chunk.cocoa.reject": "2.23.1",
                "sdk-deprecation.profile.cocoa.reject": "2.23.1",
            }
        ):
            process_profile_task(profile=profile)

    if dropped:
        _process_vroomrs_profile.assert_not_called()
        _track_outcome.assert_called_with(
            profile=profile,
            project=project,
            outcome=Outcome.FILTERED,
            categories=[category],
            reason="rejected sdk",
        )
    else:
        _process_vroomrs_profile.assert_called()


@patch("sentry.profiles.task._symbolicate_profile")
@patch("sentry.profiles.task._deobfuscate_profile")
@patch("sentry.profiles.task._process_vroomrs_profile")
@django_db_all
@pytest.mark.parametrize(
    "profile",
    ["sample_v1_profile", "sample_v2_profile"],
)
def test_process_profile_task_should_flip_project_flag(
    _process_vroomrs_profile: mock.MagicMock,
    _deobfuscate_profile: mock.MagicMock,
    _symbolicate_profile: mock.MagicMock,
    profile: str | dict[str, Any],
    organization: Any,
    project: Project,
    request: pytest.FixtureRequest,
) -> None:
    with patch(
        "sentry.receivers.onboarding.record_first_profile",
    ) as mock_record_first_profile:
        first_profile_received.connect(mock_record_first_profile, weak=False)
    _process_vroomrs_profile.return_value = True
    _deobfuscate_profile.return_value = True
    _symbolicate_profile.return_value = True

    profile = cast("dict[str, Any]", request.getfixturevalue(cast("str", profile)))
    profile["organization_id"] = organization.id
    profile["project_id"] = project.id

    assert not project.flags.has_profiles
    process_profile_task(profile=profile)

    mock_record_first_profile.assert_called_once_with(
        signal=first_profile_received,
        sender=Project,
        project=project,
    )
    project.refresh_from_db()
    assert project.flags.has_profiles


@override_options({"profiling.killswitch.ingest-profiles": [{"project_id": "2"}]})
@pytest.mark.parametrize("headers", [{}, {"project_id": "1"}])
@patch("sentry.profiles.task.process_profile_task")
@django_db_all
def test_process_profile_from_kafka(
    mock_process_profile_task: mock.MagicMock, headers: dict[str, str]
) -> None:
    payload = msgpack.packb(
        {
            "organization_id": 1,
            "project_id": 1,
            "key_id": 1,
            "received": 1700000000,
            "payload": json.dumps({"platform": "android", "profile": ""}),
        }
    )

    process_profile_from_kafka(payload, headers)

    mock_process_profile_task.assert_called_with(payload=payload, sampled=True)


@patch("sentry.profiles.task.process_profile_task")
@override_options({"profiling.killswitch.ingest-profiles": [{"project_id": "1"}]})
@django_db_all
def test_process_profile_from_kafka_killswitch(
    mock_process_profile_task: mock.MagicMock,
) -> None:
    payload = msgpack.packb(
        {
            "organization_id": 1,
            "project_id": 1,
            "key_id": 1,
            "received": 1700000000,
            "payload": json.dumps({"platform": "android", "profile": ""}),
        }
    )

    process_profile_from_kafka(payload, {"project_id": "1"})

    mock_process_profile_task.assert_not_called()


def test_adjust_instruction_addr_sample_format() -> None:
    original_frames = [
        {"instruction_addr": "0xdeadbeef"},
        {"instruction_addr": "0xbeefdead"},
        {"instruction_addr": "0xfeedface"},
    ]
    profile: dict[str, Any] = {
        "version": "1",
        "platform": "cocoa",
        "profile": {
            "frames": original_frames.copy(),
            "stacks": [[1, 0], [0, 1, 2]],
        },
        "debug_meta": {"images": []},
    }

    _, stacktraces, _ = _prepare_frames_from_profile(profile, profile["platform"])
    assert profile["profile"]["stacks"] == [[3, 0], [4, 1, 2]]
    frames = stacktraces[0]["frames"]

    for i in range(3):
        assert frames[i] == original_frames[i]

    assert frames[3] == {"instruction_addr": "0xbeefdead", "adjust_instruction_addr": False}
    assert frames[4] == {"instruction_addr": "0xdeadbeef", "adjust_instruction_addr": False}


def test_adjust_instruction_addr_original_format() -> None:
    profile = {
        "platform": "cocoa",
        "sampled_profile": {
            "samples": [
                {
                    "frames": [
                        {"instruction_addr": "0xdeadbeef", "platform": "native"},
                        {"instruction_addr": "0xbeefdead", "platform": "native"},
                    ],
                }
            ]
        },
        "debug_meta": {"images": []},
    }

    _, stacktraces, _ = _prepare_frames_from_profile(profile, str(profile["platform"]))
    frames = stacktraces[0]["frames"]

    assert not frames[0]["adjust_instruction_addr"]
    assert "adjust_instruction_addr" not in frames[1]
