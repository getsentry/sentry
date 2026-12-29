import {GitHubIntegrationProviderFixture} from 'sentry-fixture/githubIntegrationProvider';
import {GitLabIntegrationProviderFixture} from 'sentry-fixture/gitlabIntegrationProvider';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {OrganizationIntegrationsFixture} from 'sentry-fixture/organizationIntegrations';

import {
  act,
  render,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

import * as pipelineModal from 'sentry/components/pipeline/modal';
import type {
  IntegrationProvider,
  OrganizationIntegration,
} from 'sentry/types/integrations';

import IntegrationDetailedView from './integrationDetailedView';
import IntegrationListDirectory from './integrationListDirectory';
import type {IntegrationHealth} from './useIntegrationHealth';

const FAILED_AT = '2026-12-09T10:00:00Z';
const CHECKED_AT = '2026-12-16T09:00:00Z';
const HEALTH_URL = '/organizations/org-slug/integrations/health/';

function HealthFixture(params: Partial<IntegrationHealth> = {}): IntegrationHealth {
  return {
    integrationId: '1',
    requirement: 'access',
    reason: 'ip_allow_list',
    firstFailedAt: FAILED_AT,
    lastFailedAt: CHECKED_AT,
    lastSuccessAt: null,
    ...params,
  };
}

function GitHubFixture(
  params: Partial<OrganizationIntegration> = {}
): OrganizationIntegration {
  return OrganizationIntegrationsFixture({
    id: '1',
    name: 'acme-labs',
    domainName: 'github.com/acme-labs',
    accountType: 'Organization',
    externalId: '123',
    provider: {
      ...OrganizationIntegrationsFixture().provider,
      key: 'github',
      slug: 'github',
      name: 'GitHub',
    },
    ...params,
  });
}

function mockProvider(
  provider: IntegrationProvider,
  integrations: OrganizationIntegration[]
) {
  MockApiClient.addMockResponse({
    url: '/organizations/org-slug/config/integrations/',
    body: {providers: [provider]},
  });
  MockApiClient.addMockResponse({
    url: '/organizations/org-slug/integrations/',
    body: integrations,
  });
}

function routerConfig(slug: string, tab = 'overview') {
  return {
    routes: [
      '/settings/:orgId/integrations/:integrationSlug/',
      '/settings/:orgId/integrations/:integrationSlug/:integrationId/',
    ],
    location: {pathname: `/settings/org-slug/integrations/${slug}/`, query: {tab}},
  };
}

describe('Integration health', () => {
  const organization = OrganizationFixture({
    access: ['org:integrations', 'org:write'],
    features: ['integration-health'],
  });

  beforeEach(() => {
    MockApiClient.clearMockResponses();
  });

  describe('integrations list', () => {
    beforeEach(() => {
      mockProvider(GitHubIntegrationProviderFixture(), [
        GitHubFixture(),
        GitHubFixture({id: '2', name: 'acme-web'}),
        GitHubFixture({id: '3', name: 'acme-old', status: 'disabled'}),
      ]);
      for (const url of [
        '/organizations/org-slug/sentry-apps/',
        '/sentry-apps/',
        '/doc-integrations/',
        '/organizations/org-slug/sentry-app-installations/',
      ]) {
        MockApiClient.addMockResponse({url, body: []});
      }
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/legacy-webhooks/',
        body: {projects: []},
      });
    });

    it('counts the active configurations that are not working', async () => {
      MockApiClient.addMockResponse({
        url: HEALTH_URL,
        body: [
          HealthFixture(),
          HealthFixture({integrationId: '2', reason: null, lastSuccessAt: CHECKED_AT}),
          HealthFixture({integrationId: '3'}),
        ],
      });

      render(<IntegrationListDirectory />, {organization});

      const row = await screen.findByTestId('github');
      expect(await within(row).findByText('1 not working')).toBeInTheDocument();
      expect(within(row).getByText('3 Configurations')).toBeInTheDocument();
      expect(within(row).getByText('1 disabled')).toBeInTheDocument();
    });

    it('still shows the list when health fails to load', async () => {
      const request = MockApiClient.addMockResponse({url: HEALTH_URL, statusCode: 500});

      render(<IntegrationListDirectory />, {organization});

      expect(await screen.findByText('3 Configurations')).toBeInTheDocument();
      await waitFor(() => expect(request).toHaveBeenCalled());
      expect(screen.queryByText(/not working/)).not.toBeInTheDocument();
    });

    it('does not ask for health without the feature', async () => {
      const request = MockApiClient.addMockResponse({
        url: HEALTH_URL,
        body: [HealthFixture()],
      });

      render(<IntegrationListDirectory />, {organization: OrganizationFixture()});

      expect(await screen.findByText('3 Configurations')).toBeInTheDocument();
      expect(request).not.toHaveBeenCalled();
    });
  });

  it('leads from the overview to the installations that are not working', async () => {
    mockProvider(GitHubIntegrationProviderFixture(), [
      GitHubFixture(),
      GitHubFixture({id: '2', name: 'acme-mobile', domainName: 'github.com/acme-mobile'}),
      GitHubFixture({id: '3', name: 'acme-web'}),
    ]);
    MockApiClient.addMockResponse({
      url: HEALTH_URL,
      body: [
        HealthFixture(),
        HealthFixture({integrationId: '2', reason: 'installation_suspended'}),
      ],
    });

    render(<IntegrationDetailedView />, {
      organization,
      initialRouterConfig: routerConfig('github'),
    });

    expect(
      await screen.findByText("2 of your 3 GitHub installations aren't working")
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Sentry can't access acme-labs and acme-mobile\./)
    ).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'See what to fix'}));

    expect(
      await screen.findByText("GitHub is blocking Sentry's IP addresses")
    ).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Open GitHub settings'})).toHaveAttribute(
      'href',
      'https://github.com/organizations/acme-labs/settings/security'
    );
    expect(
      screen.getByRole('button', {name: "See Sentry's IP addresses"})
    ).toBeInTheDocument();
    expect(screen.getByText('The Sentry app is suspended on GitHub')).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Unsuspend on GitHub'})).toHaveAttribute(
      'href',
      'https://github.com/organizations/acme-mobile/settings/installations/123'
    );
    expect(
      screen.getAllByTestId('integration-status').map(status => status.textContent)
    ).toEqual(['not working', 'not working', 'enabled']);
  });

  it('tells members who cannot fix it to ask someone who can', async () => {
    mockProvider(GitHubIntegrationProviderFixture(), [GitHubFixture()]);
    MockApiClient.addMockResponse({url: HEALTH_URL, body: [HealthFixture()]});

    render(<IntegrationDetailedView />, {
      organization: OrganizationFixture({
        access: ['org:read'],
        features: ['integration-health'],
      }),
      initialRouterConfig: routerConfig('github', 'configurations'),
    });

    expect(
      await screen.findByText(
        /Ask an organization owner, manager, or admin in Sentry to fix this\./
      )
    ).toBeInTheDocument();
    expect(
      screen.queryByRole('button', {name: 'Open GitHub settings'})
    ).not.toBeInTheDocument();
  });

  it('goes through the install flow to replace a login that stopped working', async () => {
    const integration = GitHubFixture({
      name: 'acme',
      domainName: 'gitlab.acme.example/acme',
      externalId: 'gitlab.acme.example:42-1',
      provider: {
        ...OrganizationIntegrationsFixture().provider,
        key: 'gitlab',
        slug: 'gitlab',
        name: 'GitLab',
      },
    });
    mockProvider(GitLabIntegrationProviderFixture(), [integration]);
    MockApiClient.addMockResponse({
      url: HEALTH_URL,
      body: [HealthFixture({reason: 'identity_not_valid'})],
    });
    const openPipeline = jest
      .spyOn(pipelineModal, 'openPipelineModal')
      .mockImplementation(() => {});

    render(<IntegrationDetailedView />, {
      organization,
      initialRouterConfig: routerConfig('gitlab', 'configurations'),
    });
    expect(
      await screen.findByText("Sentry's GitLab login no longer works")
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Reconnect GitLab'}));

    expect(openPipeline).toHaveBeenCalledWith(
      expect.objectContaining({type: 'integration', provider: 'gitlab'})
    );

    // Reconnecting updates the same installation.
    act(() => openPipeline.mock.lastCall![0].onComplete?.(integration as never));

    expect(await screen.findByText(/^acme was reconnected\./)).toBeInTheDocument();
  });

  it('says when reconnecting added another installation', async () => {
    const integration = GitHubFixture();
    mockProvider(GitHubIntegrationProviderFixture(), [integration]);
    MockApiClient.addMockResponse({
      url: HEALTH_URL,
      body: [HealthFixture({reason: 'installation_not_found'})],
    });
    const openPipeline = jest
      .spyOn(pipelineModal, 'openPipelineModal')
      .mockImplementation(() => {});

    const {router} = render(<IntegrationDetailedView />, {
      organization,
      initialRouterConfig: routerConfig('github', 'configurations'),
    });
    await userEvent.click(
      await screen.findByRole('button', {name: 'Reinstall on GitHub'})
    );
    const installed = GitHubFixture({id: '9', name: 'acme-new'});
    act(() => openPipeline.mock.lastCall![0].onComplete?.(installed as never));

    expect(
      await screen.findByText(
        'acme-new was added as a new installation. Uninstall acme-labs if you no longer need it.'
      )
    ).toBeInTheDocument();
    expect(router.location.pathname).toBe('/settings/org-slug/integrations/github/9/');
  });
});
