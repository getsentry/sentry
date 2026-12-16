import pytest
from scm.errors import (
    InstallationInactive,
    InstallationNotFound,
    MalformedExternalId,
    PathIsDirectory,
    ProviderNotFound,
    RateLimitExceeded,
    RepositoryInactive,
    RepositoryNotFound,
    ResourceBadRequest,
    ResourceForbidden,
    ResourceNotFound,
    ResourceServerError,
    ResourceUnauthorized,
    SCMCodedError,
    UnhandledException,
)

from sentry.scm.errors import to_api_error
from sentry.shared_integrations.exceptions import (
    ApiError,
    ApiForbiddenError,
    ApiHostError,
    ApiInvalidRequestError,
    ApiRateLimitedError,
    ApiUnauthorized,
)

URL = "https://api.bitbucket.org/2.0/repositories/acme"


def test_status_with_its_own_api_error() -> None:
    error = ResourceUnauthorized(
        detail="unauthorized",
        status_code=401,
        response_content='{"error": {"message": "Unauthorized"}}',
        request_url=URL,
    )

    api_error = to_api_error(error)

    assert type(api_error) is ApiUnauthorized
    assert api_error.code == 401
    assert api_error.json == {"error": {"message": "Unauthorized"}}
    assert api_error.url == URL


def test_other_status() -> None:
    error = ResourceServerError(
        detail="server error",
        status_code=500,
        response_content='{"error": {"message": "Something broke"}}',
        request_url=URL,
    )

    api_error = to_api_error(error)

    assert type(api_error) is ApiError
    assert api_error.code == 500
    assert api_error.json == {"error": {"message": "Something broke"}}


def test_transport_failure_is_the_clients_error() -> None:
    host_error = ApiHostError("Unable to reach host: api.bitbucket.org", url=URL)
    error = UnhandledException(detail="ApiHostError")
    error.__cause__ = host_error

    assert to_api_error(error) is host_error


@pytest.mark.parametrize(
    ("error", "api_error_cls", "code"),
    [
        (ResourceBadRequest(detail="bad path"), ApiInvalidRequestError, 400),
        (ResourceUnauthorized(), ApiUnauthorized, 401),
        (ResourceForbidden(), ApiForbiddenError, 403),
        (ResourceNotFound(detail="acme/widget"), ApiError, 404),
        (InstallationNotFound(), ApiError, 404),
        (InstallationInactive(), ApiError, 404),
        (PathIsDirectory(), ApiError, 404),
        (ProviderNotFound(), ApiError, 404),
        (RepositoryNotFound(), ApiError, 404),
        (RepositoryInactive(), ApiError, 404),
        (RateLimitExceeded(), ApiRateLimitedError, 429),
    ],
)
def test_error_without_a_response(
    error: SCMCodedError, api_error_cls: type[ApiError], code: int
) -> None:
    api_error = to_api_error(error)

    assert type(api_error) is api_error_cls
    assert api_error.code == code
    assert str(api_error) == error.message


def test_unknown_error_without_a_response() -> None:
    api_error = to_api_error(MalformedExternalId())

    assert type(api_error) is ApiError
    assert api_error.code is None
    assert str(api_error) == "The repository's external ID was malformed."
