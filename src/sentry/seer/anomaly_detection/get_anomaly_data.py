import contextlib
import logging
from collections.abc import Callable, Mapping
from typing import Any, Literal

from django.conf import settings
from urllib3 import BaseHTTPResponse, HTTPConnectionPool, Retry
from urllib3.exceptions import MaxRetryError, TimeoutError

from sentry.conf.server import (
    SEER_ANOMALY_DETECTION_ALERT_DATA_URL,
    SEER_ANOMALY_DETECTION_ENDPOINT_URL,
)
from sentry.incidents.utils.types import AnomalyDetectionEvaluationValues
from sentry.net.http import connection_from_url
from sentry.seer.anomaly_detection.types import (
    AlertInSeer,
    AnomalyDetectionConfig,
    AnomalyDetectionSeasonality,
    AnomalyDetectionSensitivity,
    AnomalyDetectionThresholdType,
    AnomalyThresholdDataPoint,
    AnomalyType,
    DataSourceType,
    DetectAnomaliesRequest,
    DetectAnomaliesResponse,
    GetAnomalyThresholdDataRequest,
    SeerDetectorDataResponse,
    TimeSeriesPoint,
)
from sentry.seer.anomaly_detection.utils import get_aggregate_type, translate_direction
from sentry.seer.signed_seer_api import SeerViewerContext, make_signed_seer_api_request
from sentry.snuba.models import QuerySubscription, SnubaQuery
from sentry.utils import json, metrics
from sentry.utils.json import JSONDecodeError
from sentry.viewer_context import (
    Actor,
    ActorType,
    ViewerContext,
    get_viewer_context,
    viewer_context_scope,
)

logger = logging.getLogger(__name__)

# All outcomes recorded on the ``sentry.seer.anomaly_detection.detect_anomalies``
# counter. Add new values here (and to the classifier in
# ``get_anomaly_data_from_seer``) rather than emitting an ad-hoc string.
_Outcome = Literal[
    "success",
    "invalid_input",
    "timeout",
    "http_error",
    "decode_error",
    "json_error",
    "seer_reported_failure",
    "no_alert_timeseries",
    "alert_not_found",
    "empty_timeseries",
    "no_data",
    "missing_anomaly_type",
]


def _log_and_emit(
    log_fn: Callable[..., None],
    msg: str,
    *,
    outcome: _Outcome,
    dataset: str,
    extra: Mapping[str, Any],
    tags: Mapping[str, str | int] | None = None,
) -> None:
    """Log ``msg`` via ``log_fn`` and emit the outcome counter alongside it.

    ``log_fn`` is passed as a first-class argument so the level (warning /
    error / exception) remains visible at each call site, and so that
    ``logger.exception`` is still invoked from inside its ``except`` block
    (required to capture ``sys.exc_info``).

    Tag keys allowed on ``tags``, in addition to ``outcome`` and ``dataset``
    (which are always set):

    * ``error`` — exception class name (timeout / decode_error / json_error)
    * ``response_status`` — HTTP status (http_error / decode_error / json_error)

    Do not add free-form values (org/subscription IDs, Seer error messages,
    etc.) — those belong in the log ``extra`` payload.
    """
    log_fn(msg, extra=extra)
    metrics.incr(
        "sentry.seer.anomaly_detection.detect_anomalies",
        sample_rate=1.0,
        tags={"outcome": outcome, "dataset": dataset, **(tags or {})},
    )


def _adjust_timestamps_for_time_window(
    data_points: list[TimeSeriesPoint] | list[AnomalyThresholdDataPoint],
    time_window_seconds: int,
    detector_created_at: float,
) -> None:
    """
    Adjust timestamps in-place to be one time window behind for data points
    that were created after the detector was created. Historical data points
    (before detector creation) remain unchanged.

    Seer returns end-of-bucket timestamps, but we want start-of-bucket timestamps
    for data points generated after the detector was created.
    """
    for point in data_points:
        if point["timestamp"] >= detector_created_at:
            point["timestamp"] = point["timestamp"] - time_window_seconds


SEER_ANOMALY_DETECTION_CONNECTION_POOL = connection_from_url(
    settings.SEER_ANOMALY_DETECTION_URL,
    timeout=settings.SEER_ANOMALY_DETECTION_TIMEOUT,
)

SEER_RETRIES = Retry(
    total=2,
    backoff_factor=0.5,
    status_forcelist=[408, 429, 502, 503, 504],
    allowed_methods=["GET", "POST"],
)


def make_detect_anomalies_request(
    body: DetectAnomaliesRequest,
    connection_pool: HTTPConnectionPool | None = None,
    viewer_context: SeerViewerContext | None = None,
) -> BaseHTTPResponse:
    return make_signed_seer_api_request(
        connection_pool or SEER_ANOMALY_DETECTION_CONNECTION_POOL,
        SEER_ANOMALY_DETECTION_ENDPOINT_URL,
        body=json.dumps(body).encode("utf-8"),
        retries=SEER_RETRIES,
        viewer_context=viewer_context,
    )


def make_get_anomaly_threshold_data_request(
    body: GetAnomalyThresholdDataRequest,
    connection_pool: HTTPConnectionPool | None = None,
    viewer_context: SeerViewerContext | None = None,
    timeout: float | None = None,
    retries: int | Retry = SEER_RETRIES,
) -> BaseHTTPResponse:
    return make_signed_seer_api_request(
        connection_pool or SEER_ANOMALY_DETECTION_CONNECTION_POOL,
        SEER_ANOMALY_DETECTION_ALERT_DATA_URL,
        body=json.dumps(body).encode("utf-8"),
        timeout=timeout,
        retries=retries,
        viewer_context=viewer_context,
    )


def get_anomaly_data_from_seer(
    sensitivity: AnomalyDetectionSensitivity,
    seasonality: AnomalyDetectionSeasonality,
    threshold_type: AnomalyDetectionThresholdType,
    subscription: QuerySubscription,
    subscription_update: AnomalyDetectionEvaluationValues,
) -> list[TimeSeriesPoint] | None:
    snuba_query: SnubaQuery = subscription.snuba_query
    aggregation_value = subscription_update.get("value")
    source_id = subscription.id
    source_type = DataSourceType.SNUBA_QUERY_SUBSCRIPTION
    dataset = snuba_query.dataset

    if aggregation_value is None or str(aggregation_value) == "nan":
        _log_and_emit(
            logger.warning,
            "Invalid aggregation value",
            outcome="invalid_input",
            dataset=dataset,
            extra={"source_id": source_id, "source_type": source_type},
        )
        return None

    extra_data: dict[str, object] = {
        "subscription_id": subscription.id,
        "organization_id": subscription.project.organization_id,
        "project_id": subscription.project_id,
        "source_id": source_id,
        "source_type": source_type,
    }
    timestamp = subscription_update.get("timestamp")
    assert timestamp

    anomaly_detection_config = AnomalyDetectionConfig(
        time_period=int(snuba_query.time_window / 60),
        sensitivity=sensitivity,
        direction=translate_direction(threshold_type),
        expected_seasonality=seasonality,
    )
    if aggregate_type := get_aggregate_type(snuba_query.aggregate):
        anomaly_detection_config["aggregate"] = aggregate_type
    context = AlertInSeer(
        id=None,
        source_id=source_id,
        source_type=source_type,
        cur_window=TimeSeriesPoint(timestamp=timestamp.timestamp(), value=aggregation_value),
    )
    detect_anomalies_request = DetectAnomaliesRequest(
        organization_id=subscription.project.organization_id,
        project_id=subscription.project_id,
        config=anomaly_detection_config,
        context=context,
    )
    extra_data["dataset"] = dataset
    try:
        logger.info("Sending subscription update data to Seer", extra=extra_data)
        viewer_context = SeerViewerContext(organization_id=subscription.project.organization_id)
        scope: contextlib.AbstractContextManager[None] = contextlib.nullcontext()
        if get_viewer_context() is None:
            scope = viewer_context_scope(
                ViewerContext(
                    actor=Actor(type=ActorType.SYSTEM),
                    organization_id=subscription.project.organization_id,
                    project_id=subscription.project_id,
                )
            )

        with scope:
            response = make_detect_anomalies_request(
                detect_anomalies_request, viewer_context=viewer_context
            )
    except (TimeoutError, MaxRetryError) as e:
        _log_and_emit(
            logger.warning,
            "Timeout error when hitting anomaly detection endpoint",
            outcome="timeout",
            dataset=dataset,
            extra=extra_data,
            tags={"error": type(e).__name__},
        )
        return None

    if response.status > 400:
        _log_and_emit(
            logger.error,
            "Error when hitting Seer detect anomalies endpoint",
            outcome="http_error",
            dataset=dataset,
            extra={"response_data": response.data, **extra_data},
            tags={"response_status": response.status},
        )
        return None
    try:
        decoded_data = response.data.decode("utf-8")
    except AttributeError:
        _log_and_emit(
            logger.exception,
            "Failed to parse Seer anomaly detection response",
            outcome="decode_error",
            dataset=dataset,
            extra={
                "ad_config": anomaly_detection_config,
                "context": context,
                "response_data": response.data,
                "response_code": response.status,
            },
            tags={
                "error": "AttributeError",
                "response_status": response.status,
            },
        )
        return None

    try:
        results: DetectAnomaliesResponse = json.loads(decoded_data)
    except JSONDecodeError:
        _log_and_emit(
            logger.exception,
            "Failed to parse Seer anomaly detection response",
            outcome="json_error",
            dataset=dataset,
            extra={
                "ad_config": anomaly_detection_config,
                "context": context,
                "response_data": decoded_data,
                "response_code": response.status,
            },
            tags={
                "error": "JSONDecodeError",
                "response_status": response.status,
            },
        )
        return None

    if not results.get("success"):
        detailed_error_message = str(results.get("message") or "<unknown>")
        # We want Sentry to group them by error message.
        msg = f"Error when hitting Seer detect anomalies endpoint: {detailed_error_message}"
        value = context["cur_window"]["value"]
        extra_data["value"] = value
        extra_data["value_str"] = str(value)  # Explicit string to catch NaN/Inf, just in case
        if detailed_error_message == "No timeseries data found for alert":
            failure_outcome: _Outcome = "no_alert_timeseries"
        elif detailed_error_message.startswith(
            "Alert with id "
        ) and detailed_error_message.endswith(" not found"):
            failure_outcome = "alert_not_found"
        else:
            failure_outcome = "seer_reported_failure"
        _log_and_emit(
            logger.warning,
            msg,
            outcome=failure_outcome,
            dataset=dataset,
            extra=extra_data,
        )
        return None

    ts = results.get("timeseries")
    if not ts:
        _log_and_emit(
            logger.warning,
            "Seer anomaly detection response returned no potential anomalies",
            outcome="empty_timeseries",
            dataset=dataset,
            extra={
                "ad_config": anomaly_detection_config,
                "context": context,
                "response_data": results.get("message"),
            },
        )
        return None

    # Classify successful responses that downstream callers (e.g.
    # AnomalyDetectionHandler) will still treat as failures. This is purely
    # observational — the return value is unchanged.
    anomaly_type = ts[0].get("anomaly", {}).get("anomaly_type")
    if anomaly_type == AnomalyType.NO_DATA.value:
        outcome: _Outcome = "no_data"
    elif anomaly_type is None:
        outcome = "missing_anomaly_type"
    else:
        outcome = "success"
    metrics.incr(
        "sentry.seer.anomaly_detection.detect_anomalies",
        sample_rate=1.0,
        tags={"outcome": outcome, "dataset": dataset},
    )
    return ts


def get_anomaly_threshold_data_from_seer(
    subscription: QuerySubscription,
    start: float,
    end: float,
    timeout: float | None = None,
    retries: int | Retry = SEER_RETRIES,
) -> list[AnomalyThresholdDataPoint] | None:
    """
    Get anomaly detection threshold data from Seer for a specific query subscription and time range.
    Returns data points with yhat_lower and yhat_upper threshold values.
    """
    source_id = subscription.id
    source_type = DataSourceType.SNUBA_QUERY_SUBSCRIPTION

    body = GetAnomalyThresholdDataRequest(
        alert=AlertInSeer(id=None, source_id=source_id, source_type=source_type),
        start=start,
        end=end,
    )
    viewer_context = SeerViewerContext(organization_id=subscription.project.organization_id)
    try:
        response = make_get_anomaly_threshold_data_request(
            body, viewer_context=viewer_context, timeout=timeout, retries=retries
        )
    except (TimeoutError, MaxRetryError):
        logger.warning("anomaly_threshold.timeout_error_hitting_seer_endpoint")
        return None

    if response.status >= 400:
        logger.error(
            "anomaly_threshold.seer_http_error",
            extra={
                "response_data": response.data,
                "payload": body,
                "status": response.status,
            },
        )
        return None

    try:
        results: SeerDetectorDataResponse = json.loads(response.data.decode("utf-8"))
    except JSONDecodeError:
        logger.exception(
            "anomaly_threshold.failed_to_parse_seer_detector_data_response",
            extra={
                "response_data": response.data,
                "payload": body,
            },
        )
        return None

    if not results.get("success"):
        detailed_error_message = results.get("message", "<unknown>")
        logger.warning(
            "anomaly_threshold.seer_returned_failure",
            extra={"error_message": detailed_error_message},
        )
        return None

    data = results.get("data")
    if data:
        # Adjust timestamps to be one time window behind for data points after detector creation
        snuba_query: SnubaQuery = subscription.snuba_query
        _adjust_timestamps_for_time_window(
            data_points=data,
            time_window_seconds=snuba_query.time_window,
            detector_created_at=subscription.date_added.timestamp(),
        )
        logger.info(
            "anomaly_threshold.success",
            extra={
                "source_id": source_id,
                "source_type": source_type,
                "data_points_count": len(data),
            },
        )
    return data
