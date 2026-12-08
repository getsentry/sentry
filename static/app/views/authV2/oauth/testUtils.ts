import {screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

export async function waitForAuthorization() {
  const button = await screen.findByRole('button', {name: 'Authorize'});
  await userEvent.hover(button);
  await waitFor(() => expect(button).toBeEnabled(), {timeout: 2000});
  return button;
}

/** Answer the service account lookup as it does for accounts that can't manage them. */
export function mockServiceAccountsUnavailable(...organizationSlugs: string[]) {
  for (const slug of organizationSlugs) {
    MockApiClient.addMockResponse({
      url: `/organizations/${slug}/service-accounts/authorizable/`,
      statusCode: 403,
      body: {detail: 'You do not have permission to perform this action.'},
    });
  }
}
