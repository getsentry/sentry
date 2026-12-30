import {DocIntegrationFixture} from 'sentry-fixture/docIntegration';
import {
  BitbucketIntegrationConfigFixture,
  OrgOwnedAppsFixture,
  ProviderListFixture,
  PublishedAppsFixture,
  SentryAppInstallsFixture,
} from 'sentry-fixture/integrationListDirectory';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {SentryAppFixture} from 'sentry-fixture/sentryApp';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import type {Organization} from 'sentry/types/organization';
import {trackAnalytics} from 'sentry/utils/analytics';

import IntegrationListDirectory from './integrationListDirectory';

jest.mock('sentry/utils/analytics');

const mockResponse = (mocks: Array<[string, unknown]>) => {
  mocks.forEach(([url, body]) => MockApiClient.addMockResponse({url, body}));
};

describe('IntegrationListDirectory', () => {
  beforeEach(() => {
    MockApiClient.clearMockResponses();
  });

  const organization = OrganizationFixture();

  describe('Renders view', () => {
    beforeEach(() => {
      mockResponse([
        [
          `/organizations/${organization.slug}/config/integrations/`,
          ProviderListFixture(),
        ],
        [
          `/organizations/${organization.slug}/integrations/`,
          [BitbucketIntegrationConfigFixture()],
        ],
        [`/organizations/${organization.slug}/sentry-apps/`, OrgOwnedAppsFixture()],
        ['/sentry-apps/', PublishedAppsFixture()],
        ['/doc-integrations/', [DocIntegrationFixture()]],
        [
          `/organizations/${organization.slug}/sentry-app-installations/`,
          SentryAppInstallsFixture(),
        ],
        [`/organizations/${organization.slug}/legacy-webhooks/`, {projects: []}],
      ]);
    });

    it('shows installed integrations at the top in order of weight', async () => {
      render(<IntegrationListDirectory />, {organization});
      expect(await screen.findByRole('textbox', {name: 'Filter'})).toBeInTheDocument();

      [
        'bitbucket',
        'my-headband-washer-289499',
        'sample-doc',
        'clickup',
        'la-croix-monitor',
      ].map(testId => expect(screen.getByTestId(testId)).toBeInTheDocument());
    });

    it('loads integrations beyond the first 100 results', async () => {
      MockApiClient.addMockResponse({
        url: '/doc-integrations/',
        body: Array.from({length: 100}, (_, index) =>
          DocIntegrationFixture({name: `Doc ${index}`, slug: `doc-${index}`})
        ),
        headers: {
          Link: '<https://sentry.io>; rel="next"; results="true"; cursor="0:100:0"',
        },
      });
      MockApiClient.addMockResponse({
        url: '/doc-integrations/',
        body: [DocIntegrationFixture()],
        match: [MockApiClient.matchQuery({cursor: '0:100:0'})],
      });

      render(<IntegrationListDirectory />, {organization});

      expect(await screen.findByTestId('sample-doc')).toBeInTheDocument();
      expect(screen.getByTestId('doc-0')).toBeInTheDocument();
    });

    it('shows integrations that match the search query', async () => {
      render(<IntegrationListDirectory />, {organization});
      expect(await screen.findByRole('textbox', {name: 'Filter'})).toBeInTheDocument();

      await userEvent.type(screen.getByRole('textbox', {name: 'Filter'}), 'it');
      await userEvent.keyboard('{enter}');

      expect(screen.getByText('Bitbucket')).toBeInTheDocument();
      expect(screen.getByText('La Croix Monitor')).toBeInTheDocument();
    });

    it('replaces the search param and removes it when the search is cleared', async () => {
      const {router} = render(<IntegrationListDirectory />, {
        organization,
        initialRouterConfig: {
          location: {
            pathname: `/settings/${organization.slug}/integrations/`,
            query: {other: 'kept'},
          },
        },
      });
      const filter = await screen.findByRole('textbox', {name: 'Filter'});

      await userEvent.type(filter, 'it{enter}');
      await waitFor(() =>
        expect(router.location.query).toEqual({other: 'kept', search: 'it'})
      );
      expect(router.historyAction).toBe('REPLACE');

      await userEvent.clear(filter);
      await userEvent.keyboard('{enter}');
      await waitFor(() => expect(router.location.query).toEqual({other: 'kept'}));
    });

    it('tracks searches with the number of results shown', async () => {
      const {router} = render(<IntegrationListDirectory />, {organization});
      expect(await screen.findByRole('textbox', {name: 'Filter'})).toBeInTheDocument();

      await userEvent.type(screen.getByRole('textbox', {name: 'Filter'}), 'it');
      await userEvent.keyboard('{enter}');

      expect(trackAnalytics).toHaveBeenLastCalledWith(
        'integrations.directory_item_searched',
        expect.objectContaining({search_term: 'it', num_results: 2})
      );

      router.navigate('/mock-pathname/?category=unpublished');
      await userEvent.type(screen.getByRole('textbox', {name: 'Filter'}), 'it');
      await userEvent.keyboard('{enter}');

      expect(trackAnalytics).toHaveBeenLastCalledWith(
        'integrations.directory_item_searched',
        expect.objectContaining({search_term: 'it', num_results: 1})
      );

      // The legacy webhook row renders as a result, so it counts as one
      router.navigate('/mock-pathname/');
      await userEvent.type(screen.getByRole('textbox', {name: 'Filter'}), 'legacy');
      await userEvent.keyboard('{enter}');

      expect(screen.getByText('Webhooks (Legacy)')).toBeInTheDocument();
      expect(trackAnalytics).toHaveBeenLastCalledWith(
        'integrations.directory_item_searched',
        expect.objectContaining({search_term: 'legacy', num_results: 1})
      );
    });
  });

  describe('Sales-only integrations', () => {
    const salesOnlyApp = SentryAppFixture({
      name: 'Sales Led',
      slug: 'sales-led',
      uuid: 'b3a1f0c4-7c55-4d0e-9a54-0d6f1c0e2f11',
      status: 'published',
      owner: {id: 2, slug: 'another-org'},
      metadata: {sales_only: true},
    });

    function mockDirectory(org: Organization, installs: unknown[] = []) {
      mockResponse([
        [`/organizations/${org.slug}/config/integrations/`, ProviderListFixture()],
        [`/organizations/${org.slug}/integrations/`, []],
        [`/organizations/${org.slug}/sentry-apps/`, []],
        ['/sentry-apps/', [...PublishedAppsFixture(), salesOnlyApp]],
        ['/doc-integrations/', []],
        [`/organizations/${org.slug}/sentry-app-installations/`, installs],
        [`/organizations/${org.slug}/legacy-webhooks/`, {projects: []}],
      ]);
    }

    it('hides them from the directory and search without the feature', async () => {
      mockDirectory(organization);
      render(<IntegrationListDirectory />, {organization});

      expect(await screen.findByTestId('clickup')).toBeInTheDocument();
      expect(screen.queryByTestId('sales-led')).not.toBeInTheDocument();

      await userEvent.type(screen.getByRole('textbox', {name: 'Filter'}), 'Sales{enter}');
      expect(screen.queryByText('Sales Led')).not.toBeInTheDocument();
    });

    it('lists them for organizations with the feature', async () => {
      const enterpriseOrg = OrganizationFixture({features: ['integrations-sales-only']});
      mockDirectory(enterpriseOrg);
      render(<IntegrationListDirectory />, {organization: enterpriseOrg});

      expect(await screen.findByTestId('sales-led')).toBeInTheDocument();
    });

    it('keeps listing them for organizations that already installed them', async () => {
      mockDirectory(organization, [
        {
          ...SentryAppInstallsFixture()[0],
          app: {slug: salesOnlyApp.slug, uuid: salesOnlyApp.uuid},
        },
      ]);
      render(<IntegrationListDirectory />, {organization});

      expect(await screen.findByTestId('sales-led')).toBeInTheDocument();
    });
  });

  describe('Legacy webhook entry', () => {
    const webhookOrg = OrganizationFixture();

    beforeEach(() => {
      mockResponse([
        [`/organizations/${webhookOrg.slug}/config/integrations/`, ProviderListFixture()],
        [
          `/organizations/${webhookOrg.slug}/integrations/`,
          [BitbucketIntegrationConfigFixture()],
        ],
        [`/organizations/${webhookOrg.slug}/sentry-apps/`, OrgOwnedAppsFixture()],
        ['/sentry-apps/', PublishedAppsFixture()],
        ['/doc-integrations/', [DocIntegrationFixture()]],
        [
          `/organizations/${webhookOrg.slug}/sentry-app-installations/`,
          SentryAppInstallsFixture(),
        ],
      ]);
    });

    it('shows webhook entry with projects configured', async () => {
      MockApiClient.addMockResponse({
        url: `/organizations/${webhookOrg.slug}/legacy-webhooks/`,
        body: {
          projects: [
            {
              projectId: 1,
              projectSlug: 'my-project',
              projectName: 'My Project',
              projectPlatform: 'javascript',
              enabled: true,
            },
          ],
        },
      });

      render(<IntegrationListDirectory />, {organization: webhookOrg});
      expect(await screen.findByText('Webhooks (Legacy)')).toBeInTheDocument();
      expect(screen.getByTestId('legacy-webhooks')).toBeInTheDocument();
    });
  });
});
