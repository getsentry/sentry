from collections.abc import Collection, Mapping, Sequence

from rest_framework.exceptions import ErrorDetail


def find_error_code(detail: object, codes: Collection[str]) -> str | None:
    """The first code in `codes` that DRF validation errors carry, if any."""
    if isinstance(detail, ErrorDetail):
        return detail.code if detail.code in codes else None
    if isinstance(detail, Mapping):
        values: Sequence[object] = list(detail.values())
    elif isinstance(detail, list):
        values = detail
    else:
        return None
    for value in values:
        code = find_error_code(value, codes)
        if code:
            return code
    return None


def with_error_code(errors: Mapping[str, object], codes: Collection[str]) -> dict[str, object]:
    """
    `errors` with a top-level `code` from `codes`, so API clients can tell
    failures apart without matching on messages. `code` goes after the field
    errors: the frontend shows the first string in the body as the message.
    """
    code = find_error_code(errors, codes)
    return {**errors, "code": code} if code else dict(errors)
