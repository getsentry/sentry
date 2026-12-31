"""Compile a customer's prompt into a classifier, and keep the result until it's saved."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any, Literal
from uuid import uuid4

import pydantic
from rest_framework import status
from rest_framework.exceptions import APIException, Throttled, ValidationError
from urllib3.exceptions import HTTPError

from sentry.api.utils import ServiceUnavailable
from sentry.models.project import Project
from sentry.ratelimits import backend as ratelimiter
from sentry.seer.models.seer_api_models import SeerApiError
from sentry.seer.oneshot import run_oneshot
from sentry.telemetry_classifiers.compiled_prompt import PredicateQuestion, SeerDecisionPrompt
from sentry.telemetry_classifiers.types import TelemetryClassifierOutputType
from sentry.utils import metrics
from sentry.utils.redis import redis_clusters

logger = logging.getLogger(__name__)

COMPILE_ONESHOT_ID = "telemetry_classifier_compile"
# Longer than Seer's own timeout for the model call.
COMPILE_TIMEOUT_SECONDS = 30
COMPILED_CLASSIFIER_TTL = timedelta(hours=24)
USER_COMPILES_PER_MINUTE = 25
ORGANIZATION_COMPILES_PER_HOUR = 100

RejectionReason = Literal[
    "unsafe", "too_vague", "multiple_questions", "not_answerable", "unsupported_output_type"
]

REJECTION_MESSAGES: dict[RejectionReason, str] = {
    "unsafe": "This prompt can't be used for a classifier.",
    "too_vague": "This prompt is too vague. Describe what should count as a match.",
    "multiple_questions": "This prompt asks several questions. Create a classifier for each one.",
    "not_answerable": "The data this classifier reads can't answer this.",
    "unsupported_output_type": "Only yes or no questions are supported.",
}


class CompiledClassifier(pydantic.BaseModel):
    natural_language_prompt: str
    dataset: str
    compiled_prompt: SeerDecisionPrompt
    name: str
    result_attribute: str


class _Compiled(pydantic.BaseModel):
    status: Literal["ok"]
    question: PredicateQuestion
    name: str
    result_attribute: str


class _Rejected(pydantic.BaseModel):
    status: Literal["rejected"]
    reason: RejectionReason
    explanation: str
    fitting_output_type: Literal["choice", "score"] | None = None


class CompileFailed(APIException):
    status_code = status.HTTP_502_BAD_GATEWAY
    default_detail = "The prompt couldn't be turned into a classifier. Try again."


def compile_classifier(
    natural_language_prompt: str, dataset: str, project: Project, user_id: int | None
) -> CompiledClassifier:
    """Compile a prompt with Seer. Raises API exceptions that endpoints can return as they are."""
    if _is_rate_limited(project.organization_id, user_id):
        _count("rate_limited")
        raise Throttled(detail="Too many prompts were compiled. Try again later.")
    result = _run_compile(natural_language_prompt, dataset, project, user_id)
    try:
        if result.get("status") == "rejected":
            rejection = _Rejected.parse_obj(result)
        else:
            compiled = _Compiled.parse_obj(result)
            _count("success")
            return CompiledClassifier(
                natural_language_prompt=natural_language_prompt,
                dataset=dataset,
                compiled_prompt=SeerDecisionPrompt(
                    runner="seer_decision", version=1, question=compiled.question
                ),
                name=compiled.name,
                result_attribute=compiled.result_attribute,
            )
    except pydantic.ValidationError as error:
        _count("invalid_response")
        logger.exception(
            "telemetry_classifiers.compile.invalid_response", extra={"project_id": project.id}
        )
        raise CompileFailed from error

    _count(rejection.reason, fitting_output_type=rejection.fitting_output_type)
    raise ValidationError(
        {
            "naturalLanguagePrompt": [REJECTION_MESSAGES[rejection.reason]],
            "code": rejection.reason,
            "explanation": rejection.explanation,
        }
    )


def _is_rate_limited(organization_id: int, user_id: int | None) -> bool:
    if user_id is not None and ratelimiter.is_limited(
        f"telemetry-classifiers:compile:user:{user_id}", limit=USER_COMPILES_PER_MINUTE, window=60
    ):
        return True
    return ratelimiter.is_limited(
        f"telemetry-classifiers:compile:org:{organization_id}",
        limit=ORGANIZATION_COMPILES_PER_HOUR,
        window=60 * 60,
    )


def _run_compile(
    natural_language_prompt: str, dataset: str, project: Project, user_id: int | None
) -> dict[str, Any]:
    try:
        return run_oneshot(
            COMPILE_ONESHOT_ID,
            {
                "custom_prompt": natural_language_prompt,
                "dataset": dataset,
                "allowed_output_types": [TelemetryClassifierOutputType.BINARY.value],
            },
            project.organization,
            user_id=user_id,
            timeout=COMPILE_TIMEOUT_SECONDS,
        )
    except HTTPError as error:
        _count("seer_unavailable")
        raise ServiceUnavailable from error
    except SeerApiError as error:
        _count("seer_error")
        if error.status == 429:
            raise Throttled from error
        if error.status >= 500:
            raise ServiceUnavailable from error
        logger.exception(
            "telemetry_classifiers.compile.seer_error", extra={"project_id": project.id}
        )
        raise CompileFailed from error


def save_compiled_classifier(compiled: CompiledClassifier, project: Project) -> str:
    """Keep a compiled classifier for COMPILED_CLASSIFIER_TTL and return its compile ID."""
    compile_id = uuid4().hex
    redis_clusters.get("default").set(
        _compiled_key(project, compile_id), compiled.json(), ex=COMPILED_CLASSIFIER_TTL
    )
    return compile_id


def get_compiled_classifier(compile_id: str, project: Project) -> CompiledClassifier | None:
    """Return a classifier compiled for this project, or None if it doesn't exist or expired."""
    compiled = redis_clusters.get("default").get(_compiled_key(project, compile_id))
    return None if compiled is None else CompiledClassifier.parse_raw(compiled)


def _compiled_key(project: Project, compile_id: str) -> str:
    return f"telemetry-classifiers:compiled:{project.id}:{compile_id}"


def _count(outcome: str, *, fitting_output_type: str | None = None) -> None:
    metrics.incr(
        "telemetry_classifiers.compile",
        tags={"outcome": outcome, "fitting_output_type": fitting_output_type or "none"},
    )
