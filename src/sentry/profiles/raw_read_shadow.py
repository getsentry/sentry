"""
Shadow reads for the raw profile and raw chunk endpoints.

Vroom serves these endpoints today. To find out whether Sentry can serve them
by itself, the endpoints also read the same blob through vroomrs while the
vroom call is in flight, and record whether the two payloads match. The vroom
response is always the one returned.
"""

import logging
from collections.abc import Callable
from concurrent.futures import Future
from typing import Literal

import vroomrs
from django.http import HttpResponse

from sentry.models.files.utils import get_profiles_storage
from sentry.utils import json, metrics
from sentry.utils.concurrent import ContextPropagatingThreadPoolExecutor

logger = logging.getLogger(__name__)

# Enough distinct paths to see the shape of a mismatch without logging a whole profile.
MAX_REPORTED_PATHS = 20

# The shadow read starts with the vroom call, so it is usually done when vroom
# answers. This caps how long a slow read can delay the response after that.
SHADOW_TIMEOUT_SECONDS = 1.0

RawReadKind = Literal["profile", "chunk"]


def proxy_raw_profile_with_shadow(
    proxy: Callable[[], HttpResponse], organization_id: int, project_id: int, profile_id: str
) -> HttpResponse:
    # Same path as vroom's profile.StoragePath, which drops the dashes from the ID.
    storage_path = f"{organization_id}/{project_id}/{profile_id.replace('-', '')}"
    return _proxy_with_shadow(
        proxy,
        "profile",
        storage_path,
        lambda blob: vroomrs.decompress_profile(blob).to_json_bytes(),
    )


def proxy_raw_chunk_with_shadow(
    proxy: Callable[[], HttpResponse],
    organization_id: int,
    project_id: int,
    profiler_id: str,
    chunk_id: str,
) -> HttpResponse:
    # Same path as vroom's chunk.StoragePath, which uses the IDs as given.
    storage_path = f"{organization_id}/{project_id}/{profiler_id}/{chunk_id}"
    return _proxy_with_shadow(
        proxy,
        "chunk",
        storage_path,
        lambda blob: vroomrs.decompress_profile_chunk(blob).to_json_bytes(),
    )


def _proxy_with_shadow(
    proxy: Callable[[], HttpResponse],
    kind: RawReadKind,
    storage_path: str,
    blob_to_json: Callable[[bytes], bytes],
) -> HttpResponse:
    """Call vroom and read the blob through vroomrs at the same time, then compare."""
    pool = ContextPropagatingThreadPoolExecutor(max_workers=1, thread_name_prefix=__name__)
    try:
        shadow = pool.submit(_read_through_vroomrs, storage_path, blob_to_json)
        response = proxy()
        _compare(response, shadow, kind, storage_path)
        return response
    finally:
        # Don't wait for a read that timed out: the response is ready.
        pool.shutdown(wait=False)


def _read_through_vroomrs(storage_path: str, blob_to_json: Callable[[bytes], bytes]) -> bytes:
    with get_profiles_storage().open(storage_path) as f:
        return blob_to_json(f.read())


def _compare(
    vroom_response: HttpResponse, shadow: Future[bytes], kind: RawReadKind, storage_path: str
) -> None:
    # Vroom's errors (bad IDs, missing blobs) have no payload to compare.
    if vroom_response.status_code != 200:
        return

    # The shadow read must never change what the endpoint returns.
    try:
        from_vroomrs = shadow.result(timeout=SHADOW_TIMEOUT_SECONDS)
        paths = diff_paths(json.loads(vroom_response.content), json.loads(from_vroomrs))
    except TimeoutError:
        metrics.incr("profiling.raw_read_shadow", tags={"kind": kind, "result": "timeout"})
        return
    except Exception:
        logger.exception(
            "profiling.raw_read_shadow.error",
            extra={"kind": kind, "storage_path": storage_path},
        )
        metrics.incr("profiling.raw_read_shadow", tags={"kind": kind, "result": "error"})
        return

    if not paths:
        metrics.incr("profiling.raw_read_shadow", tags={"kind": kind, "result": "match"})
        return

    metrics.incr("profiling.raw_read_shadow", tags={"kind": kind, "result": "mismatch"})
    logger.warning(
        "profiling.raw_read_shadow.mismatch",
        extra={"kind": kind, "storage_path": storage_path, "paths": paths},
    )


def diff_paths(from_vroom: object, from_vroomrs: object) -> list[str]:
    """
    Return the sorted JSON paths where the two payloads differ, up to
    MAX_REPORTED_PATHS. List indices collapse to `[]`, so one field that
    differs in every frame shows up once. Only paths are reported, never
    values, because the values are customer data.
    """
    paths: set[str] = set()
    _collect_diff_paths(from_vroom, from_vroomrs, "$", paths)
    return sorted(paths)


def _collect_diff_paths(
    from_vroom: object, from_vroomrs: object, path: str, paths: set[str]
) -> None:
    if len(paths) >= MAX_REPORTED_PATHS:
        return
    if isinstance(from_vroom, dict) and isinstance(from_vroomrs, dict):
        for key in sorted(from_vroom.keys() | from_vroomrs.keys()):
            child = f"{path}.{key}"
            if key not in from_vroomrs:
                _add_path(f"{child} (only in vroom)", paths)
            elif key not in from_vroom:
                _add_path(f"{child} (only in vroomrs)", paths)
            else:
                _collect_diff_paths(from_vroom[key], from_vroomrs[key], child, paths)
    elif isinstance(from_vroom, list) and isinstance(from_vroomrs, list):
        if len(from_vroom) != len(from_vroomrs):
            _add_path(f"{path} (length)", paths)
            return
        for vroom_item, vroomrs_item in zip(from_vroom, from_vroomrs):
            _collect_diff_paths(vroom_item, vroomrs_item, f"{path}[]", paths)
    elif from_vroom != from_vroomrs:
        _add_path(path, paths)


def _add_path(path: str, paths: set[str]) -> None:
    if len(paths) < MAX_REPORTED_PATHS:
        paths.add(path)
