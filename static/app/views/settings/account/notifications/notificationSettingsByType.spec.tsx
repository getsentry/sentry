import {NotificationDefaultsFixture} from 'sentry-fixture/notificationDefaults';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {UserFixture} from 'sentry-fixture/user';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';
import {selectEvent} from 'sentry-test/selectEvent';

import {ConfigStore} from 'sentry/stores/configStore';
import {OrganizationsStore} from 'sentry/stores/organizationsStore';
import type {OrganizationIntegration} from 'sentry/types/integrations';
import type {Organization} from 'sentry/types/organization';

import type {NotificationOptionsObject, NotificationProvidersObject} from './constants';
import {NotificationSettingsByType} from './notificationSettingsByType';
import type {Identity} from './types';

function renderMockRequests({
  notificationOptions = [],
  notificationProviders = [],
  identities = [],
  organizationIntegrations = [],
}: {
  identities?: Identity[];
  notificationOptions?: NotificationOptionsObject[];
  notificationProviders?: NotificationProvidersObject[];
  organizationIntegrations?: OrganizationIntegration[];
}) {
  MockApiClient.addMockResponse({
    url: '/users/me/notification-options/',
    method: 'GET',
    body: notificationOptions,
  });

  MockApiClient.addMockResponse({
    url: '/users/me/notification-providers/',
    method: 'GET',
    body: notificationProviders,
  });

  MockApiClient.addMockResponse({
    url: '/users/me/identities/',
    method: 'GET',
    body: identities,
  });

  MockApiClient.addMockResponse({
    url: '/users/me/organization-integrations/',
    method: 'GET',
    body: organizationIntegrations,
    match: [MockApiClient.matchQuery({provider: ['slack', 'slack_staging']})],
  });

  MockApiClient.addMockResponse({
    url: '/organizations/org-slug/projects/',
    method: 'GET',
    body: [{id: '4', slug: 'foo', name: 'foo'}],
  });
}

function renderComponent({
  notificationOptions = [],
  notificationProviders = [],
  identities = [],
  organizationIntegrations = [],
  organization,
  organizations = [],
  notificationType = 'alerts',
}: {
  identities?: Identity[];
  notificationOptions?: NotificationOptionsObject[];
  notificationProviders?: NotificationProvidersObject[];
  notificationType?: string;
  organization?: Organization;
  organizationIntegrations?: OrganizationIntegration[];
  organizations?: Organization[];
}) {
  const org = OrganizationFixture();
  renderMockRequests({
    notificationOptions,
    notificationProviders,
    identities,
    organizationIntegrations,
  });
  organizations = organizations.length ? organizations : [org];

  OrganizationsStore.load(organizations);

  return render(<NotificationSettingsByType notificationType={notificationType} />, {
    organization,
  });
}

describe('NotificationSettingsByType', () => {
  beforeEach(() => {
    OrganizationsStore.init();
    MockApiClient.addMockResponse({
      url: '/notification-defaults/',
      method: 'GET',
      body: NotificationDefaultsFixture(),
    });
  });

  afterEach(() => {
    MockApiClient.clearMockResponses();
    jest.clearAllMocks();
  });
  it('should render when default is disabled', async () => {
    renderComponent({
      notificationOptions: [
        {
          id: '1',
          scopeIdentifier: '2',
          scopeType: 'user',
          type: 'alerts',
          value: 'never',
        },
      ],
    });

    // There is only one field and it is the default and it is set to "off".
    await screen.findByRole('combobox', {name: 'Issue Alerts'});
    expect(screen.getByText('Off')).toBeInTheDocument();
  });

  it('should default to the subdomain org', async () => {
    const organization = OrganizationFixture();
    const otherOrganization = OrganizationFixture({
      id: '2',
      slug: 'other-org',
      name: 'other org',
    });
    ConfigStore.set('customerDomain', {
      ...ConfigStore.get('customerDomain')!,
      subdomain: otherOrganization.slug,
    });
    // renderMockRequests({
    //   alerts: {user: {me: {email: 'always', slack: 'always'}}},
    // });
    const projectsMock = MockApiClient.addMockResponse({
      url: `/organizations/${otherOrganization.slug}/projects/`,
      method: 'GET',
      body: [],
    });
    renderComponent({organizations: [organization, otherOrganization]});
    expect(await screen.findByText(otherOrganization.name)).toBeInTheDocument();
    expect(projectsMock).toHaveBeenCalledTimes(1);
  });

  it('clarifies the Spike Protection notification default scope', async () => {
    renderComponent({notificationType: 'spikeProtection'});

    expect(
      await screen.findByRole('combobox', {name: 'Spike Protection Notifications'})
    ).toBeInTheDocument();
    expect(
      screen.getByText('This is the default for all projects under all organizations.')
    ).toBeInTheDocument();
  });

  it('renders all the quota subcategories', async () => {
    renderComponent({notificationType: 'quota'});

    // check for all the quota subcategories
    expect(
      await screen.findByText(
        'Receive notifications when your organization exceeds the following limits.'
      )
    ).toBeInTheDocument();
    expect(screen.getByText('Errors')).toBeInTheDocument();
    expect(screen.getByText('Transactions')).toBeInTheDocument();
    expect(screen.getByText('Spans')).toBeInTheDocument();
    expect(screen.getByText('Session Replays')).toBeInTheDocument();
    expect(screen.getByText('Attachments')).toBeInTheDocument();
    expect(screen.getByText('Seer Budget')).toBeInTheDocument();
    expect(screen.getByText('Spend Allocations')).toBeInTheDocument();
  });
  it('adds a project override and removes it', async () => {
    renderComponent({});

    await selectEvent.select(await screen.findByText('Project\u2026'), 'foo');
    await selectEvent.select(screen.getByText('Value\u2026'), 'On');

    const addSettingMock = MockApiClient.addMockResponse({
      url: '/users/me/notification-options/',
      method: 'PUT',
      body: {
        id: '7',
        scopeIdentifier: '4',
        scopeType: 'project',
        type: 'alerts',
        value: 'always',
      },
    });

    // click the add button
    await userEvent.click(screen.getByRole('button', {name: 'Add override'}));
    expect(addSettingMock).toHaveBeenCalledTimes(1);

    // check it hits delete
    const deleteSettingMock = MockApiClient.addMockResponse({
      url: '/users/me/notification-options/7/',
      method: 'DELETE',
      body: {},
    });
    await userEvent.click(screen.getByRole('button', {name: 'Delete'}));
    expect(deleteSettingMock).toHaveBeenCalledTimes(1);
  });
  it('edits a project override', async () => {
    renderComponent({
      notificationOptions: [
        {
          id: '7',
          scopeIdentifier: '4',
          scopeType: 'project',
          type: 'alerts',
          value: 'always',
        },
      ],
    });
    const editSettingMock = MockApiClient.addMockResponse({
      url: '/users/me/notification-options/',
      method: 'PUT',
      body: {
        id: '7',
        scopeIdentifier: '4',
        scopeType: 'project',
        type: 'alerts',
        value: 'never',
      },
    });

    expect(await screen.findByText('foo')).toBeInTheDocument();
    await selectEvent.select(screen.getAllByText('On')[1]!, 'Off');
    await userEvent.tab();
    expect(editSettingMock).toHaveBeenCalledTimes(1);
    expect(editSettingMock).toHaveBeenCalledWith(
      expect.anything(),
      expect.objectContaining({
        data: {
          id: '7',
          scopeIdentifier: '4',
          scopeType: 'project',
          type: 'alerts',
          value: 'never',
        },
      })
    );
  });
  it('renders and sets the provider options', async () => {
    renderComponent({
      notificationProviders: [
        {
          id: '1',
          type: 'alerts',
          scopeType: 'user',
          scopeIdentifier: '1',
          provider: 'email',
          value: 'never',
        },
      ],
    });
    const changeProvidersMock = MockApiClient.addMockResponse({
      url: '/users/me/notification-providers/',
      method: 'PUT',
      body: [],
    });
    const multiSelect = await screen.findByRole('combobox', {name: 'Delivery Method'});
    await selectEvent.select(multiSelect, ['Email']);
    await userEvent.tab();
    expect(changeProvidersMock).toHaveBeenCalledTimes(1);
  });

  it('renders inbox categories as toggles without org or project overrides', async () => {
    renderComponent({
      notificationType: 'inbox',
      notificationOptions: [
        {
          id: '1',
          scopeIdentifier: '1',
          scopeType: 'user',
          type: 'inboxMentions',
          value: 'never',
        },
      ],
    });

    expect(
      await screen.findByRole('button', {name: 'Issue Assignment'})
    ).toHaveTextContent('You');
    expect(screen.getByRole('checkbox', {name: 'Mentions'})).not.toBeChecked();
    expect(screen.getByRole('checkbox', {name: 'Pull Requests Ready'})).toBeChecked();
    expect(screen.getByRole('checkbox', {name: 'Investigation'})).toBeChecked();
    expect(screen.queryByText('Completion Status')).not.toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Send notifications to'})).toHaveTextContent(
      'Email'
    );
    expect(screen.queryByText('Value\u2026')).not.toBeInTheDocument();
  });

  it('ignores issue workflow delivery methods for inbox', async () => {
    renderComponent({
      notificationType: 'inbox',
      notificationProviders: [
        {
          id: '1',
          type: 'workflow',
          scopeType: 'user',
          scopeIdentifier: '1',
          provider: 'email',
          value: 'never',
        },
      ],
    });

    expect(
      await screen.findByRole('button', {name: 'Send notifications to'})
    ).toHaveTextContent('Email');
  });

  it('saves the inbox delivery method from the dropdown', async () => {
    renderComponent({
      notificationType: 'inbox',
      notificationProviders: [
        {
          id: '1',
          type: 'inbox',
          scopeType: 'user',
          scopeIdentifier: '1',
          provider: 'email',
          value: 'never',
        },
      ],
    });
    const changeProvidersMock = MockApiClient.addMockResponse({
      url: '/users/me/notification-providers/',
      method: 'PUT',
      body: [],
    });

    await userEvent.click(
      await screen.findByRole('button', {name: 'Send notifications to'})
    );
    await userEvent.click(screen.getByRole('option', {name: 'Email'}));
    await userEvent.keyboard('{Escape}');

    await waitFor(() =>
      expect(changeProvidersMock).toHaveBeenCalledWith(
        expect.anything(),
        expect.objectContaining({
          data: expect.objectContaining({
            type: 'inbox',
            scopeType: 'user',
            providers: ['email'],
          }),
        })
      )
    );
  });

  it('turns inbox push notifications off', async () => {
    renderComponent({
      notificationType: 'inbox',
      organization: OrganizationFixture({features: ['inbox-push-notifications']}),
    });
    const changeProvidersMock = MockApiClient.addMockResponse({
      url: '/users/me/notification-providers/',
      method: 'PUT',
      body: [],
    });

    // Push is on by default, even though there are no saved settings.
    const trigger = await screen.findByRole('button', {name: 'Send notifications to'});
    expect(trigger).toHaveTextContent('Email, Push');

    await userEvent.click(trigger);
    await userEvent.click(screen.getByRole('option', {name: 'Push'}));
    await userEvent.keyboard('{Escape}');
    await waitFor(() =>
      expect(changeProvidersMock).toHaveBeenCalledWith(
        expect.anything(),
        expect.objectContaining({
          data: expect.objectContaining({
            providers: ['email'],
            disabledProviders: ['push'],
          }),
        })
      )
    );
  });

  it('turns inbox push notifications back on', async () => {
    renderComponent({
      notificationType: 'inbox',
      organization: OrganizationFixture({features: ['inbox-push-notifications']}),
      notificationProviders: [
        {
          id: '1',
          type: 'inbox',
          scopeType: 'user',
          scopeIdentifier: '1',
          provider: 'push',
          value: 'never',
        },
      ],
    });
    const changeProvidersMock = MockApiClient.addMockResponse({
      url: '/users/me/notification-providers/',
      method: 'PUT',
      body: [],
    });

    const trigger = await screen.findByRole('button', {name: 'Send notifications to'});
    expect(trigger).not.toHaveTextContent('Push');

    await userEvent.click(trigger);
    await userEvent.click(screen.getByRole('option', {name: 'Push'}));
    await userEvent.keyboard('{Escape}');
    await waitFor(() =>
      expect(changeProvidersMock).toHaveBeenCalledWith(
        expect.anything(),
        expect.objectContaining({
          data: expect.objectContaining({
            providers: ['email', 'push'],
            disabledProviders: undefined,
          }),
        })
      )
    );
  });

  it('hides push without the feature and does not change it on save', async () => {
    renderComponent({notificationType: 'inbox'});
    const changeProvidersMock = MockApiClient.addMockResponse({
      url: '/users/me/notification-providers/',
      method: 'PUT',
      body: [],
    });

    await userEvent.click(
      await screen.findByRole('button', {name: 'Send notifications to'})
    );
    expect(screen.queryByRole('option', {name: 'Push'})).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('option', {name: 'Email'}));
    await userEvent.keyboard('{Escape}');

    await waitFor(() =>
      expect(changeProvidersMock).toHaveBeenCalledWith(
        expect.anything(),
        expect.objectContaining({
          data: expect.objectContaining({providers: [], disabledProviders: undefined}),
        })
      )
    );
  });

  it('only offers push for inbox notifications', async () => {
    renderComponent({
      organization: OrganizationFixture({features: ['inbox-push-notifications']}),
    });

    await selectEvent.openMenu(
      await screen.findByRole('combobox', {name: 'Delivery Method'})
    );
    expect(screen.queryByText('Push')).not.toBeInTheDocument();
  });

  it('saves an inbox category toggle as a user setting', async () => {
    ConfigStore.set('user', UserFixture({id: '1'}));
    renderComponent({notificationType: 'inbox'});
    const saveSettingMock = MockApiClient.addMockResponse({
      url: '/users/me/notification-options/',
      method: 'PUT',
      body: {
        id: '7',
        scopeIdentifier: '1',
        scopeType: 'user',
        type: 'inboxPullRequestsReady',
        value: 'never',
      },
    });

    await userEvent.click(
      await screen.findByRole('checkbox', {name: 'Pull Requests Ready'})
    );

    await waitFor(() =>
      expect(saveSettingMock).toHaveBeenCalledWith(
        expect.anything(),
        expect.objectContaining({
          data: {
            type: 'inboxPullRequestsReady',
            scopeType: 'user',
            scopeIdentifier: '1',
            value: 'never',
          },
        })
      )
    );
  });

  it('adds team assignments from the assignments dropdown', async () => {
    ConfigStore.set('user', UserFixture({id: '1'}));
    renderComponent({notificationType: 'inbox'});
    const saveYouMock = MockApiClient.addMockResponse({
      url: '/users/me/notification-options/',
      method: 'PUT',
      match: [MockApiClient.matchData({type: 'inboxAssignments'})],
      body: {
        id: '7',
        scopeIdentifier: '1',
        scopeType: 'user',
        type: 'inboxAssignments',
        value: 'always',
      },
    });
    const saveTeamMock = MockApiClient.addMockResponse({
      url: '/users/me/notification-options/',
      method: 'PUT',
      match: [MockApiClient.matchData({type: 'inboxTeamAssignments'})],
      body: {
        id: '8',
        scopeIdentifier: '1',
        scopeType: 'user',
        type: 'inboxTeamAssignments',
        value: 'always',
      },
    });

    await userEvent.click(await screen.findByRole('button', {name: 'Issue Assignment'}));
    expect(screen.getByRole('option', {name: 'You'})).toHaveAttribute(
      'aria-selected',
      'true'
    );
    expect(screen.getByRole('option', {name: 'Your Team'})).toHaveAttribute(
      'aria-selected',
      'false'
    );
    await userEvent.click(screen.getByRole('option', {name: 'Your Team'}));
    await userEvent.keyboard('{Escape}');

    // Both recipients are saved, including the unchanged one.
    await waitFor(() =>
      expect(saveYouMock).toHaveBeenCalledWith(
        expect.anything(),
        expect.objectContaining({
          data: {
            type: 'inboxAssignments',
            scopeType: 'user',
            scopeIdentifier: '1',
            value: 'always',
          },
        })
      )
    );
    expect(saveTeamMock).toHaveBeenCalledWith(
      expect.anything(),
      expect.objectContaining({
        data: {
          type: 'inboxTeamAssignments',
          scopeType: 'user',
          scopeIdentifier: '1',
          value: 'always',
        },
      })
    );
    expect(screen.getByRole('button', {name: 'Issue Assignment'})).toHaveTextContent(
      'You, Your Team'
    );
  });

  it('shows no assignment recipients when both are turned off', async () => {
    renderComponent({
      notificationType: 'inbox',
      notificationOptions: [
        {
          id: '1',
          scopeIdentifier: '1',
          scopeType: 'user',
          type: 'inboxAssignments',
          value: 'never',
        },
      ],
    });

    expect(
      await screen.findByRole('button', {name: 'Issue Assignment'})
    ).toHaveTextContent('None');
  });

  it('hides quota notifications on self-hosted', () => {
    ConfigStore.set('isSelfHosted', true);
    const {container} = renderComponent({notificationType: 'quota'});

    expect(container).toBeEmptyDOMElement();
  });
});
