import {OrganizationFixture} from 'sentry-fixture/organization';

import {SubscriptionFixture} from 'getsentry-test/fixtures/subscription';
import {render, screen} from 'sentry-test/reactTestingLibrary';

import {SubscriptionStore} from 'getsentry/stores/subscriptionStore';
import SeerAutomationProjects from 'getsentry/views/seerAutomation/projects';

describe('SeerAutomationProjects', () => {
  function mockEndpoints(organization: ReturnType<typeof OrganizationFixture>) {
    SubscriptionStore.set(organization.slug, SubscriptionFixture({organization}));
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/seer/projects/`,
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/integrations/coding-agents/`,
      body: {integrations: []},
    });
  }

  afterEach(() => {
    MockApiClient.clearMockResponses();
  });

  it('keeps the project filters when opening defaults', async () => {
    const organization = OrganizationFixture();
    mockEndpoints(organization);
    const pathname = `/settings/${organization.slug}/seer/projects/`;

    render(<SeerAutomationProjects />, {
      organization,
      initialRouterConfig: {
        location: {pathname, query: {name: 'backend', project: ['1', '2']}},
      },
    });

    expect(await screen.findByRole('button', {name: 'Defaults'})).toHaveAttribute(
      'href',
      `${pathname}defaults/?name=backend&project=1&project=2`
    );
  });

  it('describes linked repositories for token-billed orgs', async () => {
    const organization = OrganizationFixture({features: ['token-billed-seer-enabled']});
    mockEndpoints(organization);

    render(<SeerAutomationProjects />, {organization});

    expect(
      await screen.findByText(
        /Seer reads code from the repositories linked to each project/
      )
    ).toBeInTheDocument();
    expect(
      screen.queryByText(/by connecting your repositories with projects/)
    ).not.toBeInTheDocument();
  });

  it('does not promise automatic runs to token-billed orgs without a cohort', async () => {
    const organization = OrganizationFixture({
      features: ['token-billed-seer-enabled'],
      agenticTriageCohort: null,
    });
    mockEndpoints(organization);

    render(<SeerAutomationProjects />, {organization});

    expect(
      await screen.findByText(/Run Autofix on any issue to find its root cause/)
    ).toBeInTheDocument();
    expect(screen.queryByText(/automatically process and fix/)).not.toBeInTheDocument();
  });

  it('describes automatic runs to token-billed orgs in a cohort', async () => {
    const organization = OrganizationFixture({
      features: ['token-billed-seer-enabled'],
      agenticTriageCohort: 'seat',
    });
    mockEndpoints(organization);

    render(<SeerAutomationProjects />, {organization});

    expect(
      await screen.findByText(/automatically process and fix actionable issues/)
    ).toBeInTheDocument();
  });

  it('asks other orgs to connect repositories with projects', async () => {
    const organization = OrganizationFixture();
    mockEndpoints(organization);

    render(<SeerAutomationProjects />, {organization});

    expect(
      await screen.findByText(/by connecting your repositories with projects/)
    ).toBeInTheDocument();
  });
});
