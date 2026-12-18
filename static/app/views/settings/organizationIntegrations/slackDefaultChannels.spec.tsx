import {OrganizationFixture} from 'sentry-fixture/organization';
import {OrganizationIntegrationsFixture} from 'sentry-fixture/organizationIntegrations';
import {ProjectFixture} from 'sentry-fixture/project';

import {render, screen, waitFor} from 'sentry-test/reactTestingLibrary';
import {selectEvent} from 'sentry-test/selectEvent';

import {ProjectsStore} from 'sentry/stores/projectsStore';

import {SlackDefaultChannels} from './slackDefaultChannels';

describe('SlackDefaultChannels', () => {
  const integration = OrganizationIntegrationsFixture({id: '1', name: 'Acme'});
  const project = ProjectFixture({id: '2', slug: 'backend'});

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    ProjectsStore.loadInitialData([project]);
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/integrations/1/channels/',
      body: {
        results: [
          {id: 'C1', display: '#general'},
          {id: 'C2', display: '#backend'},
        ],
      },
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/integrations/',
      body: [integration, OrganizationIntegrationsFixture({id: '9', name: 'Other'})],
    });
  });

  it('sets the organization default channel', async () => {
    const organization = OrganizationFixture({defaultSlackChannel: null});
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/slack-default-channels/',
      body: [],
    });
    const request = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/',
      method: 'PUT',
      body: {
        ...organization,
        defaultSlackChannel: {
          integrationId: '1',
          channelId: 'C1',
          channelName: 'general',
        },
      },
    });

    render(<SlackDefaultChannels integration={integration} />, {organization});

    await selectEvent.select(
      await screen.findByRole('combobox', {name: 'Organization Default'}),
      '#general'
    );

    await waitFor(() =>
      expect(request).toHaveBeenCalledWith(
        '/organizations/org-slug/',
        expect.objectContaining({
          data: {defaultSlackChannel: {integrationId: '1', channelId: 'C1'}},
        })
      )
    );
    expect(
      screen.getByText('No projects override the organization default channel.')
    ).toBeInTheDocument();
  });

  it('changes a project override', async () => {
    const organization = OrganizationFixture({
      defaultSlackChannel: {integrationId: '1', channelId: 'C1', channelName: 'general'},
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/slack-default-channels/',
      body: [
        {projectId: '2', integrationId: '1', channelId: 'C1', channelName: 'general'},
      ],
    });
    const request = MockApiClient.addMockResponse({
      url: '/projects/org-slug/backend/',
      method: 'PUT',
      body: project,
    });

    render(<SlackDefaultChannels integration={integration} />, {organization});

    await selectEvent.select(
      await screen.findByRole('combobox', {name: 'backend'}),
      '#backend'
    );

    await waitFor(() =>
      expect(request).toHaveBeenCalledWith(
        '/projects/org-slug/backend/',
        expect.objectContaining({
          data: {defaultSlackChannel: {integrationId: '1', channelId: 'C2'}},
        })
      )
    );
  });

  it('is read-only while another workspace holds the defaults', async () => {
    const organization = OrganizationFixture({
      defaultSlackChannel: {integrationId: '9', channelId: 'C9', channelName: 'alerts'},
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/slack-default-channels/',
      body: [],
    });

    render(<SlackDefaultChannels integration={integration} />, {organization});

    expect(await screen.findByRole('button', {name: 'Open Other'})).toHaveAttribute(
      'href',
      '/settings/org-slug/integrations/slack/9/'
    );
    expect(screen.getByRole('combobox', {name: 'Organization Default'})).toBeDisabled();
  });
});
