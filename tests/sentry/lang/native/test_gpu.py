from __future__ import annotations

from typing import Any

from sentry.lang.native.gpu import apply_gpu_crash_symbolication
from sentry.tasks.store import normalize_event

FOUND = "658794f3a75293d1"
MISSING = "0000000000000002"
NAMES = {"sentry:project": "Sentry", "studio-s3": "Studio S3", "studio-http": "Studio server"}


def _response(shader_binaries: list[Any] | None) -> dict[str, Any]:
    response: dict[str, Any] = {
        "status": "partial",
        "handler": "aftermath",
        "fault_category": "shader_hang",
        "fault": {"type": "Timeout"},
        "gpu_state": {},
        "frames": [{"function": "HeavyComputeLoop", "module": f"shader_{FOUND}"}],
        "missing_difs": [],
    }
    if shader_binaries is not None:
        response["shader_binaries"] = shader_binaries
    return response


def _lookup(code_id: str, status: str, *candidates: dict[str, Any]) -> dict[str, Any]:
    return {"kind": "dxil", "code_id": code_id, "status": status, "candidates": list(candidates)}


def _candidate(source: str, status: str, **extra: Any) -> dict[str, Any]:
    download = {
        "status": status,
        **({"details": extra.pop("details")} if "details" in extra else {}),
    }
    return {"source": source, "download": download, **extra}


def _images(response: dict[str, Any], data: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    data = data if data is not None else {"event_id": "g" * 32, "platform": "native"}
    result = apply_gpu_crash_symbolication(data, response, NAMES)
    assert result is not None
    return (result.get("debug_meta") or {}).get("images") or []


def test_each_shader_binary_lookup_is_an_image_with_its_sources() -> None:
    images = _images(
        _response(
            [
                _lookup(
                    FOUND,
                    "found",
                    _candidate("sentry:project", "notfound"),
                    _candidate(
                        "studio-s3",
                        "ok",
                        location=f"https://b.s3.eu-north-1.amazonaws.com/65/{FOUND[2:]}/dxil",
                    ),
                ),
                _lookup(
                    MISSING,
                    "fetching_failed",
                    _candidate("sentry:project", "notfound"),
                    _candidate("studio-s3", "noperm", details="http 403"),
                ),
            ]
        )
    )

    assert images == [
        {
            "type": "dxil",
            "code_id": FOUND,
            "code_file": f"shader_{FOUND}",
            "debug_status": "found",
            "features": {
                "has_debug_info": True,
                "has_sources": False,
                "has_symbols": True,
                "has_unwind_info": False,
            },
            "candidates": [
                {
                    "source": "sentry:project",
                    "download": {"status": "notfound"},
                    "source_name": "Sentry",
                },
                {
                    "source": "studio-s3",
                    # The UI reads the features of every "ok" download.
                    "download": {
                        "status": "ok",
                        "features": {
                            "has_debug_info": True,
                            "has_sources": False,
                            "has_symbols": True,
                            "has_unwind_info": False,
                        },
                    },
                    "location": f"https://b.s3.eu-north-1.amazonaws.com/65/{FOUND[2:]}/dxil",
                    "source_name": "Studio S3",
                },
            ],
        },
        {
            "type": "dxil",
            "code_id": MISSING,
            "code_file": f"shader_{MISSING}",
            "debug_status": "fetching_failed",
            "features": {
                "has_debug_info": False,
                "has_sources": False,
                "has_symbols": False,
                "has_unwind_info": False,
            },
            "candidates": [
                {
                    "source": "sentry:project",
                    "download": {"status": "notfound"},
                    "source_name": "Sentry",
                },
                {
                    "source": "studio-s3",
                    "download": {"status": "noperm", "details": "http 403"},
                    "source_name": "Studio S3",
                },
            ],
        },
    ]


def test_an_older_teapot_adds_no_images() -> None:
    data: dict[str, Any] = {"event_id": "g" * 32, "platform": "native"}
    result = apply_gpu_crash_symbolication(data, _response(None), NAMES)
    assert result is not None
    assert "debug_meta" not in result


def test_unknown_values_are_tolerated() -> None:
    images = _images(
        _response(
            [
                "not-a-lookup",
                {"kind": "dxil", "status": "found"},
                _lookup(MISSING, "exploded", {"download": {"status": "ok"}}, _candidate("x", "ok")),
            ]
        )
    )
    (image,) = images
    assert image["debug_status"] == "other"
    # A candidate without a source is dropped; an unknown source is unnamed.
    assert [(c["source"], c["source_name"]) for c in image["candidates"]] == [("x", "unknown")]


def test_images_the_event_already_had_are_kept() -> None:
    sdk_image = {
        "type": "pe",
        "code_file": "game.exe",
        "debug_id": "3249d99d-0c40-4931-8610-f4e4fb0b6936",
    }
    data: dict[str, Any] = {"event_id": "g" * 32, "debug_meta": {"images": [sdk_image]}}
    images = _images(_response([_lookup(FOUND, "missing")]), data)
    assert [i["code_file"] for i in images] == ["game.exe", f"shader_{FOUND}"]


def test_the_images_survive_renormalization() -> None:
    # The task's event is normalized again before it is saved (tasks/store.py).
    data: dict[str, Any] = {"event_id": "a" * 32, "platform": "native"}
    applied = apply_gpu_crash_symbolication(
        data,
        _response(
            [_lookup(FOUND, "found", _candidate("studio-http", "ok", location="https://x/a/dxil"))]
        ),
        NAMES,
    )
    assert applied is not None
    (image,) = normalize_event(applied)["debug_meta"]["images"]
    assert image["type"] == "dxil"
    assert image["debug_status"] == "found"
    (candidate,) = image["candidates"]
    assert candidate["source_name"] == "Studio server"
    assert candidate["location"] == "https://x/a/dxil"
    assert candidate["download"]["features"]["has_symbols"] is True
