import {GitHubIntegrationFixture} from 'sentry-fixture/githubIntegration';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {SeerModelsFixture} from 'sentry-fixture/seerModels';

import {SubscriptionFixture} from 'getsentry-test/fixtures/subscription';
import {render, screen, waitFor} from 'sentry-test/reactTestingLibrary';

import {SubscriptionStore} from 'getsentry/stores/subscriptionStore';
import SeerAutomationAdvancedSettings from 'getsentry/views/seerAutomation/advanced';
import SeerAutomationSCMRequired from 'getsentry/views/seerAutomation/scmRequired';

describe('SeerAutomationSCMRequired', () => {
  afterEach(() => {
    MockApiClient.clearMockResponses();
  });

  it('allows free Autofix access without a paid or trial plan', async () => {
    const organization = OrganizationFixture({features: ['seer-user-billing-launch']});
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/seer/setup-check/`,
      body: {
        hasFreeAutofixAccess: true,
        billing: {hasAutofixQuota: false, hasScannerQuota: false},
      },
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/integrations/`,
      query: {integrationType: 'source_code_management'},
      body: [],
    });

    const {router} = render(<SeerAutomationSCMRequired />, {
      organization,
      initialRouterConfig: {
        location: {pathname: `/settings/${organization.slug}/seer/projects/`},
        route: '/settings/:orgId/seer/',
        children: [
          {
            path: 'projects/',
            handle: {seerSection: 'autofix'},
            element: <div>Autofix projects</div>,
          },
        ],
      },
    });

    expect(await screen.findByText('Autofix projects')).toBeInTheDocument();
    expect(router.location.pathname).toBe(
      `/settings/${organization.slug}/seer/projects/`
    );
  });

  it('does not grant free access to Code Review settings', async () => {
    const organization = OrganizationFixture({features: ['seer-user-billing-launch']});
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/seer/setup-check/`,
      body: {
        hasFreeAutofixAccess: true,
        billing: {hasAutofixQuota: false, hasScannerQuota: false},
      },
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/integrations/`,
      query: {integrationType: 'source_code_management'},
      body: [],
    });

    const {router} = render(<SeerAutomationSCMRequired />, {
      organization,
      initialRouterConfig: {
        location: {pathname: `/settings/${organization.slug}/seer/repos/`},
        route: '/settings/:orgId/seer/',
        children: [{path: 'repos/', element: <div>Code Review repositories</div>}],
      },
    });

    await waitFor(() =>
      expect(router.location.pathname).toBe(`/settings/${organization.slug}/seer/trial/`)
    );
    expect(screen.queryByText('Code Review repositories')).not.toBeInTheDocument();
  });

  it('asks token-billed orgs to connect a repository instead of starting a trial', async () => {
    const organization = OrganizationFixture({
      features: ['seer-user-billing-launch', 'token-billed-seer-enabled'],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/seer/setup-check/`,
      body: {
        hasFreeAutofixAccess: false,
        billing: {hasAutofixQuota: true, hasScannerQuota: true},
      },
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/integrations/`,
      query: {integrationType: 'source_code_management'},
      body: [],
    });

    const {router} = render(<SeerAutomationSCMRequired />, {
      organization,
      initialRouterConfig: {
        location: {pathname: `/settings/${organization.slug}/seer/projects/`},
        route: '/settings/:orgId/seer/',
        children: [
          {
            path: 'projects/',
            handle: {seerSection: 'autofix'},
            element: <div>Autofix projects</div>,
          },
        ],
      },
    });

    expect(
      await screen.findByRole('heading', {name: 'Connect a repository', level: 3})
    ).toBeInTheDocument();
    expect(screen.queryByText('Autofix projects')).not.toBeInTheDocument();
    expect(router.location.pathname).toBe(
      `/settings/${organization.slug}/seer/projects/`
    );
  });

  it('keeps Code Review gated for token-billed orgs without a repository', async () => {
    const organization = OrganizationFixture({
      features: ['seer-user-billing-launch', 'token-billed-seer-enabled'],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/seer/setup-check/`,
      body: {
        hasFreeAutofixAccess: false,
        billing: {hasAutofixQuota: true, hasScannerQuota: true},
      },
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/integrations/`,
      query: {integrationType: 'source_code_management'},
      body: [],
    });

    render(<SeerAutomationSCMRequired />, {
      organization,
      initialRouterConfig: {
        location: {pathname: `/settings/${organization.slug}/seer/repos/`},
        route: '/settings/:orgId/seer/',
        children: [{path: 'repos/', element: <div>Code Review repositories</div>}],
      },
    });

    expect(
      await screen.findByRole('heading', {name: 'Connect a repository', level: 3})
    ).toBeInTheDocument();
    expect(screen.queryByText('Code Review repositories')).not.toBeInTheDocument();
  });

  describe('Advanced settings', () => {
    function mockSeerRequests(slug: string, integrations: unknown[]) {
      MockApiClient.addMockResponse({
        url: `/organizations/${slug}/seer/chat-models/`,
        body: SeerModelsFixture(),
      });
      SubscriptionStore.set(
        slug,
        SubscriptionFixture({organization: OrganizationFixture({slug})})
      );
      MockApiClient.addMockResponse({
        url: `/organizations/${slug}/seer/setup-check/`,
        body: {
          hasFreeAutofixAccess: false,
          billing: {hasAutofixQuota: true, hasScannerQuota: true},
        },
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${slug}/integrations/`,
        query: {integrationType: 'source_code_management'},
        body: integrations,
      });
    }

    it('renders for token-billed orgs without a repository', async () => {
      const organization = OrganizationFixture({
        features: ['seer-user-billing-launch', 'token-billed-seer-enabled'],
      });
      mockSeerRequests(organization.slug, []);

      render(<SeerAutomationSCMRequired />, {
        organization,
        initialRouterConfig: {
          location: {pathname: `/settings/${organization.slug}/seer/advanced/`},
          route: '/settings/:orgId/seer/',
          children: [
            {
              path: 'advanced/',
              handle: {seerSection: 'advanced'},
              element: <SeerAutomationAdvancedSettings />,
            },
          ],
        },
      });

      expect(
        await screen.findByRole('heading', {name: 'Advanced Settings'})
      ).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Connect a repository'})).toHaveAttribute(
        'href',
        `/settings/${organization.slug}/repos/`
      );
      expect(
        screen.queryByRole('checkbox', {name: 'Enable Code Generation'})
      ).not.toBeInTheDocument();
    });

    it('shows code generation to token-billed orgs with a repository', async () => {
      const organization = OrganizationFixture({
        features: ['seer-user-billing-launch', 'token-billed-seer-enabled'],
      });
      mockSeerRequests(organization.slug, [GitHubIntegrationFixture()]);

      render(<SeerAutomationSCMRequired />, {
        organization,
        initialRouterConfig: {
          location: {pathname: `/settings/${organization.slug}/seer/advanced/`},
          route: '/settings/:orgId/seer/',
          children: [
            {
              path: 'advanced/',
              handle: {seerSection: 'advanced'},
              element: <SeerAutomationAdvancedSettings />,
            },
          ],
        },
      });

      expect(
        await screen.findByRole('checkbox', {name: 'Enable Code Generation'})
      ).toBeInTheDocument();
      expect(
        screen.queryByRole('button', {name: 'Connect a repository'})
      ).not.toBeInTheDocument();
    });

    it('asks seat-based orgs without a repository to connect one', async () => {
      const organization = OrganizationFixture({
        features: ['seer-user-billing-launch', 'seat-based-seer-enabled'],
      });
      mockSeerRequests(organization.slug, []);

      render(<SeerAutomationSCMRequired />, {
        organization,
        initialRouterConfig: {
          location: {pathname: `/settings/${organization.slug}/seer/advanced/`},
          route: '/settings/:orgId/seer/',
          children: [
            {
              path: 'advanced/',
              handle: {seerSection: 'advanced'},
              element: <SeerAutomationAdvancedSettings />,
            },
          ],
        },
      });

      expect(
        await screen.findByRole('heading', {name: 'Connect a repository', level: 3})
      ).toBeInTheDocument();
      expect(
        screen.queryByRole('heading', {name: 'Advanced Settings'})
      ).not.toBeInTheDocument();
    });
  });
});
