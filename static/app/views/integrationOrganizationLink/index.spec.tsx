import * as Sentry from '@sentry/react';
import {ConfigFixture} from 'sentry-fixture/config';
import {IntegrationProviderFixture} from 'sentry-fixture/integrationProvider';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {VercelProviderFixture} from 'sentry-fixture/vercelIntegration';

import {
  render,
  renderGlobalModal,
  screen,
  userEvent,
  waitFor,
} from 'sentry-test/reactTestingLibrary';
import {selectEvent} from 'sentry-test/selectEvent';

import {ConfigStore} from 'sentry/stores/configStore';
import type {Organization} from 'sentry/types/organization';
import {generateOrgSlugUrl} from 'sentry/utils';
import {pick} from 'sentry/utils/object/pick';
import {testableWindowLocation} from 'sentry/utils/testableWindowLocation';
import IntegrationOrganizationLink from 'sentry/views/integrationOrganizationLink';

function setupConfigStore(organization: Organization) {
  const defaultConfig = ConfigFixture();
  window.__initialData = {
    ...defaultConfig,
    customerDomain: {
      subdomain: organization.slug,
      organizationUrl: `https://${organization.slug}.sentry.io`,
      sentryUrl: 'https://sentry.io',
    },
    links: {...defaultConfig.links, sentryUrl: 'https://sentry.io'},
  };
  ConfigStore.loadInitialData(window.__initialData);
}

function teardownConfigStore() {
  window.__initialData = ConfigFixture();
  ConfigStore.loadInitialData(window.__initialData);
}

function mockVercelInstall(organization: Organization) {
  MockApiClient.addMockResponse({
    url: `/organizations/${organization.slug}/config/integrations/`,
    match: [MockApiClient.matchQuery({provider_key: 'vercel'})],
    body: {providers: [VercelProviderFixture()]},
  });

  MockApiClient.addMockResponse({
    url: `/organizations/${organization.slug}/`,
    match: [MockApiClient.matchQuery({include_feature_flags: 1})],
    body: organization,
  });

  // Drive the API pipeline: initialize hands back the auto-advancing Vercel
  // step, which advances to the confirmation step. Confirming completes the
  // install with the new integration.
  MockApiClient.addMockResponse({
    url: `/organizations/${organization.slug}/pipeline/integration_pipeline/`,
    method: 'POST',
    match: [MockApiClient.matchData({action: 'initialize', provider: 'vercel'})],
    body: {
      step: 'oauth_login',
      stepIndex: 0,
      totalSteps: 2,
      provider: 'vercel',
      data: {state: 'pipeline-sig'},
    },
  });
  MockApiClient.addMockResponse({
    url: `/organizations/${organization.slug}/pipeline/integration_pipeline/`,
    method: 'POST',
    match: [MockApiClient.matchData({state: 'pipeline-sig'})],
    body: {
      status: 'advance',
      step: 'vercel_confirm_install',
      stepIndex: 1,
      totalSteps: 2,
      provider: 'vercel',
      data: {
        accountId: 'team_123',
        accountName: 'My Team',
        accountSlug: 'my-team',
        accountType: 'team',
        organization: organization.name,
      },
    },
  });
  MockApiClient.addMockResponse({
    url: `/organizations/${organization.slug}/pipeline/integration_pipeline/`,
    method: 'POST',
    match: [MockApiClient.matchData({accountId: 'team_123'})],
    body: {status: 'complete', data: {id: '123', provider: {key: 'vercel'}}},
  });
}

function mockBitbucketProvider(organization: Organization) {
  MockApiClient.addMockResponse({
    url: `/organizations/${organization.slug}/config/integrations/`,
    match: [MockApiClient.matchQuery({provider_key: 'bitbucket'})],
    body: {
      providers: [
        IntegrationProviderFixture({
          key: 'bitbucket',
          slug: 'bitbucket',
          name: 'Bitbucket',
        }),
      ],
    },
  });

  MockApiClient.addMockResponse({
    url: `/organizations/${organization.slug}/`,
    match: [MockApiClient.matchQuery({include_feature_flags: 1})],
    body: organization,
  });
}

describe('IntegrationOrganizationLink', () => {
  const org1 = OrganizationFixture({slug: 'org1', name: 'Organization 1'});
  const org2 = OrganizationFixture({slug: 'org2', name: 'Organization 2'});
  let getOrgsMock: jest.Mock;

  const initialRouterConfig = {
    location: {pathname: '/extensions/vercel/link/'},
    route: '/extensions/:integrationSlug/link/',
  };

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    const org1Lite = pick(org1, ['slug', 'name', 'id']);
    const org2Lite = pick(org2, ['slug', 'name', 'id']);
    getOrgsMock = MockApiClient.addMockResponse({
      url: '/organizations/',
      body: [org1Lite, org2Lite],
    });
  });

  afterEach(() => {
    teardownConfigStore();
  });

  it('selecting org changes the url', async () => {
    const preselectedOrg = OrganizationFixture({slug: 'foobar'});

    setupConfigStore(preselectedOrg);

    const getOrgMock = MockApiClient.addMockResponse({
      url: `/organizations/${preselectedOrg.slug}/`,
      match: [MockApiClient.matchQuery({include_feature_flags: 1})],
      body: preselectedOrg,
    });

    MockApiClient.addMockResponse({
      url: `/organizations/${preselectedOrg.slug}/config/integrations/`,
      match: [MockApiClient.matchQuery({provider_key: 'vercel'})],
      body: {providers: [VercelProviderFixture()]},
    });

    render(<IntegrationOrganizationLink />, {initialRouterConfig});
    expect(getOrgsMock).toHaveBeenCalled();
    expect(getOrgMock).toHaveBeenCalled();

    // Select organization
    await selectEvent.select(await screen.findByRole('combobox'), /Organization 2/);
    expect(testableWindowLocation.assign).toHaveBeenCalledWith(
      generateOrgSlugUrl(org2.slug)
    );
  });
  it('Selecting the same org as the domain allows you to install', async () => {
    setupConfigStore(org2);

    const getProviderMock = MockApiClient.addMockResponse({
      url: `/organizations/${org2.slug}/config/integrations/`,
      match: [MockApiClient.matchQuery({provider_key: 'vercel'})],
      body: {providers: [VercelProviderFixture()]},
    });

    const getOrgMock = MockApiClient.addMockResponse({
      url: `/organizations/${org2.slug}/`,
      match: [MockApiClient.matchQuery({include_feature_flags: 1})],
      body: org2,
    });

    render(<IntegrationOrganizationLink />, {initialRouterConfig});
    // Select the same organization as the domain
    await selectEvent.select(await screen.findByRole('combobox'), /Organization 2/);
    expect(testableWindowLocation.assign).not.toHaveBeenCalled();

    expect(screen.getByRole('button', {name: 'Install Vercel'})).toBeEnabled();
    expect(getProviderMock).toHaveBeenCalled();
    expect(getOrgMock).toHaveBeenCalled();
  });

  it('forwards the next param to the integration settings page after install', async () => {
    setupConfigStore(org2);
    mockVercelInstall(org2);

    render(<IntegrationOrganizationLink />, {
      organization: org2,
      initialRouterConfig: {
        location: {
          pathname: '/extensions/vercel/link/',
          query: {code: 'oauth-code', next: 'https://vercel.com/dashboard'},
        },
        route: '/extensions/:integrationSlug/link/',
      },
    });
    renderGlobalModal({organization: org2});

    await selectEvent.select(await screen.findByRole('combobox'), /Organization 2/);
    await userEvent.click(screen.getByRole('button', {name: 'Install Vercel'}));
    await userEvent.click(
      await screen.findByRole('button', {name: 'Install Vercel integration'})
    );

    await waitFor(() => {
      expect(testableWindowLocation.assign).toHaveBeenCalledWith(
        expect.stringContaining('next=https%3A%2F%2Fvercel.com%2Fdashboard')
      );
    });
    expect(testableWindowLocation.assign).toHaveBeenCalledWith(
      expect.stringContaining('/settings/integrations/vercel/123/')
    );
  });

  it('drops the next param when it is repeated', async () => {
    setupConfigStore(org2);
    mockVercelInstall(org2);

    render(<IntegrationOrganizationLink />, {
      organization: org2,
      initialRouterConfig: {
        location: {
          pathname: '/extensions/vercel/link/',
          query: {
            code: 'oauth-code',
            next: ['https://vercel.com/dashboard', 'https://example.com'],
          },
        },
        route: '/extensions/:integrationSlug/link/',
      },
    });
    renderGlobalModal({organization: org2});

    await selectEvent.select(await screen.findByRole('combobox'), /Organization 2/);
    await userEvent.click(screen.getByRole('button', {name: 'Install Vercel'}));
    await userEvent.click(
      await screen.findByRole('button', {name: 'Install Vercel integration'})
    );

    await waitFor(() => {
      expect(testableWindowLocation.assign).toHaveBeenCalledWith(
        expect.stringContaining('/settings/integrations/vercel/123/')
      );
    });
    expect(testableWindowLocation.assign).not.toHaveBeenCalledWith(
      expect.stringContaining('next=')
    );
  });

  it('confirms a Bitbucket Forge install from its signed link', async () => {
    setupConfigStore(org2);
    mockBitbucketProvider(org2);

    const initialize = MockApiClient.addMockResponse({
      url: `/organizations/${org2.slug}/pipeline/integration_pipeline/`,
      method: 'POST',
      match: [
        MockApiClient.matchData({
          action: 'initialize',
          provider: 'bitbucket',
          initialData: {signedParams: 'signed-blob'},
        }),
      ],
      body: {
        step: 'bitbucket_forge_confirm_install',
        stepIndex: 0,
        totalSteps: 1,
        provider: 'bitbucket',
        data: {
          workspace: 'bitbucket.org/acme',
          organization: org2.name,
          state: 'pipeline-sig',
        },
      },
    });
    const confirm = MockApiClient.addMockResponse({
      url: `/organizations/${org2.slug}/pipeline/integration_pipeline/`,
      method: 'POST',
      match: [MockApiClient.matchData({state: 'pipeline-sig'})],
      body: {status: 'complete', data: {id: '123', provider: {key: 'bitbucket'}}},
    });

    render(<IntegrationOrganizationLink />, {
      organization: org2,
      initialRouterConfig: {
        location: {
          pathname: '/extensions/bitbucket/link/',
          query: {signed_params: 'signed-blob'},
        },
        route: '/extensions/:integrationSlug/link/',
      },
    });
    renderGlobalModal({organization: org2});

    await selectEvent.select(await screen.findByRole('combobox'), /Organization 2/);
    await userEvent.click(screen.getByRole('button', {name: 'Install Bitbucket'}));

    expect(await screen.findByText('bitbucket.org/acme')).toBeInTheDocument();
    expect(initialize).toHaveBeenCalled();
    expect(confirm).not.toHaveBeenCalled();

    await userEvent.click(
      screen.getByRole('button', {name: 'Install Bitbucket integration'})
    );

    await waitFor(() => {
      expect(testableWindowLocation.assign).toHaveBeenCalledWith(
        expect.stringContaining('/settings/integrations/bitbucket/123/')
      );
    });
  });

  it('starts the usual Bitbucket flow without a signed link', async () => {
    setupConfigStore(org2);
    mockBitbucketProvider(org2);

    const initialize = MockApiClient.addMockResponse({
      url: `/organizations/${org2.slug}/pipeline/integration_pipeline/`,
      method: 'POST',
      match: [MockApiClient.matchData({action: 'initialize', provider: 'bitbucket'})],
      body: {
        step: 'authorize',
        stepIndex: 0,
        totalSteps: 1,
        provider: 'bitbucket',
        data: {authorizeUrl: 'https://bitbucket.org/site/addons/authorize'},
      },
    });

    render(<IntegrationOrganizationLink />, {
      organization: org2,
      initialRouterConfig: {
        location: {pathname: '/extensions/bitbucket/link/'},
        route: '/extensions/:integrationSlug/link/',
      },
    });
    renderGlobalModal({organization: org2});

    await selectEvent.select(await screen.findByRole('combobox'), /Organization 2/);
    await userEvent.click(screen.getByRole('button', {name: 'Install Bitbucket'}));

    expect(
      await screen.findByRole('button', {name: 'Authorize Bitbucket'})
    ).toBeEnabled();
    expect(initialize).toHaveBeenCalledWith(
      expect.anything(),
      expect.objectContaining({
        data: expect.not.objectContaining({initialData: expect.anything()}),
      })
    );
  });

  it('shows an error and reports to Sentry when the provider has no pipeline', async () => {
    setupConfigStore(org2);

    const captureException = jest.spyOn(Sentry, 'captureException');

    const provider = IntegrationProviderFixture({
      key: 'generic-provider',
      name: 'Generic Provider',
    });

    MockApiClient.addMockResponse({
      url: `/organizations/${org2.slug}/config/integrations/`,
      match: [MockApiClient.matchQuery({provider_key: 'generic-provider'})],
      body: {providers: [provider]},
    });

    MockApiClient.addMockResponse({
      url: `/organizations/${org2.slug}/`,
      match: [MockApiClient.matchQuery({include_feature_flags: 1})],
      body: org2,
    });

    render(<IntegrationOrganizationLink />, {
      initialRouterConfig: {
        location: {pathname: '/extensions/generic-provider/link/'},
        route: '/extensions/:integrationSlug/link/',
      },
    });

    await selectEvent.select(await screen.findByRole('combobox'), /Organization 2/);

    expect(
      await screen.findByText(/Sentry does not support installing/)
    ).toBeInTheDocument();
    expect(
      screen.queryByRole('button', {name: 'Install Generic Provider'})
    ).not.toBeInTheDocument();
    expect(captureException).toHaveBeenCalledWith(
      expect.objectContaining({
        message: 'No integration pipeline registered for generic-provider',
      })
    );
  });
});
