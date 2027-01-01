import {GitHubIntegrationProviderFixture} from 'sentry-fixture/githubIntegrationProvider';
import {GitLabIntegrationProviderFixture} from 'sentry-fixture/gitlabIntegrationProvider';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {OrganizationIntegrationsFixture} from 'sentry-fixture/organizationIntegrations';

import {
  act,
  cleanup,
  render,
  renderGlobalModal,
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
      screen.getByRole('link', {name: "See Sentry's IP addresses"})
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
    expect(screen.queryByRole('button', {name: 'Check again'})).not.toBeInTheDocument();
    expect(
      screen.queryByRole('button', {name: 'Open GitHub settings'})
    ).not.toBeInTheDocument();
  });

  describe('waiting for a check', () => {
    beforeEach(() => {
      jest.useFakeTimers();
    });

    afterEach(() => {
      try {
        cleanup();
        jest.runOnlyPendingTimers();
      } finally {
        jest.useRealTimers();
      }
    });

    it('checks again and reports that the integration works', async () => {
      const user = userEvent.setup({advanceTimers: jest.advanceTimersByTime});
      mockProvider(GitHubIntegrationProviderFixture(), [GitHubFixture()]);
      MockApiClient.addMockResponse({url: HEALTH_URL, body: [HealthFixture()]});
      const sync = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/integrations/1/repo-sync/',
        method: 'POST',
      });

      render(<IntegrationDetailedView />, {
        organization,
        initialRouterConfig: routerConfig('github', 'configurations'),
      });
      await user.click(await screen.findByRole('button', {name: 'Check again'}));

      expect(await screen.findByText('Checking acme-labs…')).toBeInTheDocument();
      expect(screen.getByText('checking')).toBeInTheDocument();
      expect(sync).toHaveBeenCalledTimes(1);

      MockApiClient.addMockResponse({
        url: HEALTH_URL,
        body: [
          HealthFixture({
            reason: null,
            firstFailedAt: null,
            lastSuccessAt: '2026-12-16T12:00:00Z',
          }),
        ],
      });

      await act(() => jest.advanceTimersByTimeAsync(5_000));

      expect(await screen.findByText('acme-labs is working again')).toBeInTheDocument();
      expect(screen.getByText('enabled')).toBeInTheDocument();
    });

    it('does not mistake a result from before the check for its answer', async () => {
      const user = userEvent.setup({advanceTimers: jest.advanceTimersByTime});
      mockProvider(GitHubIntegrationProviderFixture(), [GitHubFixture()]);
      MockApiClient.addMockResponse({url: HEALTH_URL, body: [HealthFixture()]});
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/integrations/1/repo-sync/',
        method: 'POST',
      });

      render(<IntegrationDetailedView />, {
        organization,
        initialRouterConfig: routerConfig('github', 'configurations'),
      });
      const checkAgain = await screen.findByRole('button', {name: 'Check again'});

      // The daily sync ran after the page loaded.
      MockApiClient.addMockResponse({
        url: HEALTH_URL,
        body: [HealthFixture({lastFailedAt: '2026-12-16T12:00:00Z'})],
      });
      await user.click(checkAgain);
      await act(() => jest.advanceTimersByTimeAsync(5_000));
      expect(screen.getByText('Checking acme-labs…')).toBeInTheDocument();

      MockApiClient.addMockResponse({
        url: HEALTH_URL,
        body: [HealthFixture({lastFailedAt: '2026-12-16T12:05:00Z'})],
      });
      await act(() => jest.advanceTimersByTimeAsync(5_000));
      expect(await screen.findByText(/Still not working, since/)).toBeInTheDocument();
      expect(screen.getByText('not working')).toBeInTheDocument();
    });

    it('follows two checks separately, and drops one when it is uninstalled', async () => {
      const user = userEvent.setup({advanceTimers: jest.advanceTimersByTime});
      mockProvider(GitHubIntegrationProviderFixture(), [
        GitHubFixture(),
        GitHubFixture({id: '2', name: 'acme-mobile'}),
        GitHubFixture({id: '3', name: 'acme-web'}),
      ]);
      const failing = ['1', '2', '3'].map(integrationId =>
        HealthFixture({integrationId})
      );
      MockApiClient.addMockResponse({url: HEALTH_URL, body: failing});
      for (const id of ['1', '2', '3']) {
        MockApiClient.addMockResponse({
          url: `/organizations/org-slug/integrations/${id}/repo-sync/`,
          method: 'POST',
        });
      }
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/integrations/3/',
        method: 'DELETE',
      });

      render(<IntegrationDetailedView />, {
        organization,
        initialRouterConfig: routerConfig('github', 'configurations'),
      });
      renderGlobalModal({organization});
      await screen.findAllByRole('button', {name: 'Check again'});
      for (const name of ['acme-labs', 'acme-mobile', 'acme-web']) {
        await user.click(screen.getAllByRole('button', {name: 'Check again'})[0]!);
        expect(await screen.findByText(`Checking ${name}…`)).toBeInTheDocument();
      }

      await user.click(screen.getAllByRole('button', {name: 'Uninstall'})[2]!);
      await user.click(await screen.findByRole('button', {name: 'Delete'}));
      await waitFor(() =>
        expect(screen.queryByText('Checking acme-web…')).not.toBeInTheDocument()
      );

      MockApiClient.addMockResponse({
        url: HEALTH_URL,
        body: [
          HealthFixture({reason: null, lastSuccessAt: '2026-12-16T12:00:00Z'}),
          failing[1],
        ],
      });
      await act(() => jest.advanceTimersByTimeAsync(5_000));
      expect(await screen.findByText('acme-labs is working again')).toBeInTheDocument();
      expect(screen.getByText('Checking acme-mobile…')).toBeInTheDocument();

      // The toast goes away on its own, so stop right after the ten minutes are over.
      await act(() => jest.advanceTimersByTimeAsync(10 * 60_000 - 5_000));
      // The page and the modal each render the toasts here.
      expect(
        await screen.findAllByText(
          "We couldn't get a result for acme-mobile. Try again later."
        )
      ).not.toHaveLength(0);
      expect(screen.queryByText(/result for acme-web/)).not.toBeInTheDocument();
      expect(screen.getByText('acme-labs is working again')).toBeInTheDocument();
    });

    it('keeps checking while someone looks at the overview', async () => {
      const user = userEvent.setup({advanceTimers: jest.advanceTimersByTime});
      mockProvider(GitHubIntegrationProviderFixture(), [GitHubFixture()]);
      MockApiClient.addMockResponse({url: HEALTH_URL, body: [HealthFixture()]});
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/integrations/1/repo-sync/',
        method: 'POST',
      });

      render(<IntegrationDetailedView />, {
        organization,
        initialRouterConfig: routerConfig('github', 'configurations'),
      });
      await user.click(await screen.findByRole('button', {name: 'Check again'}));
      expect(await screen.findByText('Checking acme-labs…')).toBeInTheDocument();

      await user.click(screen.getByRole('tab', {name: 'overview'}));
      expect(
        await screen.findByText("Your GitHub installation isn't working")
      ).toBeInTheDocument();

      MockApiClient.addMockResponse({
        url: HEALTH_URL,
        body: [HealthFixture({reason: null, lastSuccessAt: '2026-12-16T12:00:00Z'})],
      });
      await act(() => jest.advanceTimersByTimeAsync(5_000));

      await waitFor(() =>
        expect(
          screen.queryByText("Your GitHub installation isn't working")
        ).not.toBeInTheDocument()
      );
      await user.click(screen.getByRole('tab', {name: 'configurations'}));
      expect(await screen.findByText('acme-labs is working again')).toBeInTheDocument();
    });

    it('shows that an integration was uninstalled on the provider meanwhile', async () => {
      const user = userEvent.setup({advanceTimers: jest.advanceTimersByTime});
      mockProvider(GitHubIntegrationProviderFixture(), [GitHubFixture()]);
      MockApiClient.addMockResponse({url: HEALTH_URL, body: [HealthFixture()]});
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/integrations/1/repo-sync/',
        method: 'POST',
      });

      render(<IntegrationDetailedView />, {
        organization,
        initialRouterConfig: routerConfig('github', 'configurations'),
      });
      const checkAgain = await screen.findByRole('button', {name: 'Check again'});

      mockProvider(GitHubIntegrationProviderFixture(), [
        GitHubFixture({status: 'disabled'}),
      ]);
      const health = MockApiClient.addMockResponse({url: HEALTH_URL, body: []});
      await user.click(checkAgain);

      expect(await screen.findByText('disabled')).toBeInTheDocument();
      expect(screen.queryByText('Checking acme-labs…')).not.toBeInTheDocument();
      expect(screen.queryByText('enabled')).not.toBeInTheDocument();

      // No result will come, so it doesn't keep asking or report that it got none.
      health.mockClear();
      await act(() => jest.advanceTimersByTimeAsync(11 * 60_000));
      expect(health).not.toHaveBeenCalled();
      expect(screen.queryByText(/We couldn't get a result/)).not.toBeInTheDocument();
    });

    it('keeps the page when the integrations fail to reload', async () => {
      const user = userEvent.setup({advanceTimers: jest.advanceTimersByTime});
      mockProvider(GitHubIntegrationProviderFixture(), [GitHubFixture()]);
      MockApiClient.addMockResponse({url: HEALTH_URL, body: [HealthFixture()]});
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/integrations/1/repo-sync/',
        method: 'POST',
      });

      render(<IntegrationDetailedView />, {
        organization,
        initialRouterConfig: routerConfig('github', 'configurations'),
      });
      const checkAgain = await screen.findByRole('button', {name: 'Check again'});

      const reload = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/integrations/',
        statusCode: 500,
      });
      await user.click(checkAgain);
      await waitFor(() => expect(reload).toHaveBeenCalled());

      MockApiClient.addMockResponse({
        url: HEALTH_URL,
        body: [HealthFixture({reason: null, lastSuccessAt: '2026-12-16T12:00:00Z'})],
      });
      await act(() => jest.advanceTimersByTimeAsync(5_000));

      expect(await screen.findByText('acme-labs is working again')).toBeInTheDocument();
      expect(
        screen.queryByText('There was an error loading this integration.')
      ).not.toBeInTheDocument();
    });

    it('goes through the install flow to replace a login that stopped working', async () => {
      const user = userEvent.setup({advanceTimers: jest.advanceTimersByTime});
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
      const sync = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/integrations/1/repo-sync/',
        method: 'POST',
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
      // The daily sync failed once more since the page loaded.
      const health = MockApiClient.addMockResponse({
        url: HEALTH_URL,
        body: [
          HealthFixture({
            reason: 'identity_not_valid',
            lastFailedAt: '2026-12-17T09:00:00Z',
          }),
        ],
      });
      await user.click(screen.getByRole('button', {name: 'Reconnect GitLab'}));
      await waitFor(() => expect(health).toHaveBeenCalledTimes(1));

      expect(openPipeline).toHaveBeenCalledWith(
        expect.objectContaining({type: 'integration', provider: 'gitlab'})
      );

      // Reconnecting updates the same installation and starts a sync, so only wait for its result.
      act(() => openPipeline.mock.lastCall![0].onComplete?.(integration as never));
      await waitFor(() => expect(health).toHaveBeenCalledTimes(2));
      expect(screen.getByText('Checking acme…')).toBeInTheDocument();

      MockApiClient.addMockResponse({
        url: HEALTH_URL,
        body: [HealthFixture({reason: null, lastSuccessAt: '2026-12-17T10:00:00Z'})],
      });
      await act(() => jest.advanceTimersByTimeAsync(5_000));
      expect(await screen.findByText('acme is working again')).toBeInTheDocument();
      expect(sync).not.toHaveBeenCalled();
    });

    it('stops waiting when no result arrives', async () => {
      const user = userEvent.setup({advanceTimers: jest.advanceTimersByTime});
      mockProvider(GitHubIntegrationProviderFixture(), [GitHubFixture()]);
      const health = MockApiClient.addMockResponse({
        url: HEALTH_URL,
        body: [HealthFixture()],
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/integrations/1/repo-sync/',
        method: 'POST',
      });

      render(<IntegrationDetailedView />, {
        organization,
        initialRouterConfig: routerConfig('github', 'configurations'),
      });
      await user.click(await screen.findByRole('button', {name: 'Check again'}));
      expect(await screen.findByText('Checking acme-labs…')).toBeInTheDocument();

      health.mockClear();
      await act(() => jest.advanceTimersByTimeAsync(10 * 60_000));

      expect(
        await screen.findByText(
          "We couldn't get a result for acme-labs. Try again later."
        )
      ).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Check again'})).toBeInTheDocument();
      // Every 5 seconds for 30 seconds, then every 30 seconds.
      expect(health.mock.calls.length).toBeGreaterThan(10);
      expect(health.mock.calls.length).toBeLessThan(30);

      health.mockClear();
      await act(() => jest.advanceTimersByTimeAsync(60_000));
      expect(health).not.toHaveBeenCalled();
    });
  });

  it('offers another try when the check cannot start', async () => {
    mockProvider(GitHubIntegrationProviderFixture(), [GitHubFixture()]);
    MockApiClient.addMockResponse({url: HEALTH_URL, body: [HealthFixture()]});
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/integrations/1/repo-sync/',
      method: 'POST',
      statusCode: 500,
    });

    render(<IntegrationDetailedView />, {
      organization,
      initialRouterConfig: routerConfig('github', 'configurations'),
    });
    await userEvent.click(await screen.findByRole('button', {name: 'Check again'}));

    expect(
      await screen.findByText("Couldn't check acme-labs. Try again.")
    ).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Check again'})).toBeInTheDocument();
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
    expect(
      await screen.findByText(/Uninstalling also deletes its code mappings/)
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Reinstall on GitHub'}));
    const installed = GitHubFixture({id: '9', name: 'acme-new'});
    act(() => openPipeline.mock.lastCall![0].onComplete?.(installed as never));

    expect(
      await screen.findByText(
        'acme-new was added as a new installation. Uninstall acme-labs if you no longer need it. That also deletes its code mappings and their code owners.'
      )
    ).toBeInTheDocument();
    expect(router.location.pathname).toBe('/settings/org-slug/integrations/github/9/');
  });
});
