from collections.abc import Sequence

from sentry.service_accounts.tokens import generate_token, stored_token_fields
from sentry.silo.base import SiloMode
from sentry.testutils.cases import APITestCase
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.silo import assume_test_silo_mode


def authenticate_as_service_account(
    test_case: APITestCase,
    project_ids: Sequence[int] | None,
    scopes: Sequence[str] = ("org:read", "org:write"),
) -> None:
    """Sends the test client's requests as a service account linked to `project_ids`, or to
    every project when it's None."""
    service_account = test_case.create_service_account(
        organization=test_case.organization,
        scope_list=scopes,
        project_ids=project_ids or (),
        all_projects=project_ids is None,
    )
    token_str = generate_token(test_case.organization.slug, "https://test-region.sentry.io")
    stored = stored_token_fields(token_str)
    with assume_test_silo_mode(SiloMode.CONTROL), outbox_runner():
        test_case.create_service_account_token(
            service_account=service_account,
            organization_id=test_case.organization.id,
            name="ci",
            token_hashed=stored.token_hashed,
            token_last_characters=stored.token_last_characters,
            scope_list=list(scopes),
            created_by=test_case.user,
        )
    # Token authentication runs before session authentication, so this wins over login_as.
    test_case.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token_str}")
