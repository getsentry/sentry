from scm.errors import (
    InstallationInactive,
    InstallationNotFound,
    PathIsDirectory,
    ProviderNotFound,
    RateLimitExceeded,
    RepositoryInactive,
    RepositoryNotFound,
    ResourceBadRequest,
    ResourceForbidden,
    ResourceNotFound,
    ResourceUnauthorized,
    SCMCodedError,
    SCMError,
)

from sentry.shared_integrations.exceptions import (
    ApiConflictError,
    ApiError,
    ApiForbiddenError,
    ApiInvalidRequestError,
    ApiRateLimitedError,
    ApiUnauthorized,
)

_API_ERRORS_BY_STATUS: dict[int, type[ApiError]] = {
    400: ApiInvalidRequestError,
    401: ApiUnauthorized,
    403: ApiForbiddenError,
    409: ApiConflictError,
    429: ApiRateLimitedError,
}

# For errors scm-platform raises without a provider response.
_STATUS_BY_SCM_ERROR: dict[type[SCMCodedError], int] = {
    ResourceBadRequest: 400,
    ResourceUnauthorized: 401,
    ResourceForbidden: 403,
    ResourceNotFound: 404,
    InstallationNotFound: 404,
    InstallationInactive: 404,
    PathIsDirectory: 404,
    ProviderNotFound: 404,
    RepositoryNotFound: 404,
    RepositoryInactive: 404,
    RateLimitExceeded: 429,
}


class SCMProviderEventNotSupported(SCMError):
    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(message)


class SCMProviderNotSupported(SCMError):
    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(message)


def to_api_error(error: SCMCodedError) -> ApiError:
    """Return the ApiError the integration's own client raises for the same failure.

    Integration code classifies ApiErrors, e.g. as a broken integration, but not scm errors.
    """
    # The integration's client raised this itself, e.g. on a timeout.
    if isinstance(error.__cause__, ApiError):
        return error.__cause__
    status = error.extra_attributes.get("status_code")
    if not isinstance(status, int):
        status = _STATUS_BY_SCM_ERROR.get(type(error))
    text = error.extra_attributes.get("response_content") or error.message
    url = error.extra_attributes.get("request_url")
    error_cls = _API_ERRORS_BY_STATUS.get(status, ApiError) if status else ApiError
    return error_cls(text, code=status, url=url)
