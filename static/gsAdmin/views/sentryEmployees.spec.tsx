import {ConfigFixture} from 'sentry-fixture/config';
import {UserFixture} from 'sentry-fixture/user';

import {
  render,
  renderGlobalModal,
  screen,
  userEvent,
  waitFor,
} from 'sentry-test/reactTestingLibrary';

import {ConfigStore} from 'sentry/stores/configStore';

import {SentryEmployees} from 'admin/views/sentryEmployees';

describe('SentryEmployees', () => {
  beforeEach(() => {
    MockApiClient.addMockResponse({
      url: '/employees/',
      body: [{...UserFixture({email: 'employee@example.com'}), permissions: []}],
    });
  });

  afterEach(() => {
    MockApiClient.clearMockResponses();
  });

  it('starts a full privilege sync after confirmation', async () => {
    ConfigStore.loadInitialData(
      ConfigFixture({user: UserFixture({permissions: new Set(['users.admin'])})})
    );
    const syncRequest = MockApiClient.addMockResponse({
      url: '/_admin/customers/sentry/employees/sync-privileges/',
      method: 'POST',
      statusCode: 202,
    });

    render(<SentryEmployees />);
    renderGlobalModal();

    expect(await screen.findByText('employee@example.com')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Full Privilege Sync'}));
    expect(syncRequest).not.toHaveBeenCalled();

    await userEvent.click(await screen.findByRole('button', {name: 'Run Full Sync'}));

    await waitFor(() => expect(syncRequest).toHaveBeenCalledTimes(1));
  });

  it('hides the full privilege sync without users.admin', async () => {
    ConfigStore.loadInitialData(
      ConfigFixture({user: UserFixture({permissions: new Set()})})
    );

    render(<SentryEmployees />);

    expect(await screen.findByText('employee@example.com')).toBeInTheDocument();
    expect(
      screen.queryByRole('button', {name: 'Full Privilege Sync'})
    ).not.toBeInTheDocument();
  });
});
