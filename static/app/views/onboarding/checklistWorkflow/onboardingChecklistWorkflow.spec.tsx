import {GitHubIntegrationProviderFixture} from 'sentry-fixture/githubIntegrationProvider';
import {OrganizationIntegrationsFixture} from 'sentry-fixture/organizationIntegrations';
import {ProjectFixture} from 'sentry-fixture/project';
import {ProjectKeysFixture} from 'sentry-fixture/projectKeys';
import {RepositoryFixture} from 'sentry-fixture/repository';

import {render, screen, userEvent, within} from 'sentry-test/reactTestingLibrary';

import {ProjectsStore} from 'sentry/stores/projectsStore';

import {OnboardingChecklistWorkflow} from './onboardingChecklistWorkflow';

const githubIntegration = OrganizationIntegrationsFixture({
  id: '7',
  name: 'example-org',
  provider: {
    key: 'github',
    slug: 'github',
    name: 'GitHub',
    canAdd: true,
    canDisable: false,
    features: ['commits', 'issue-basic'],
    aspects: {},
  },
});

const linkedRepo = RepositoryFixture({
  id: '42',
  name: 'example-org/web',
  provider: {id: 'integrations:github', name: 'GitHub'},
});

describe('OnboardingChecklistWorkflow', () => {
  beforeEach(() => {
    ProjectsStore.reset();
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/config/integrations/',
      body: {providers: [GitHubIntegrationProviderFixture()]},
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/integrations/',
      body: [githubIntegration],
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/integrations/7/repos/',
      body: {
        repos: [
          {identifier: 'example-org/web', name: 'web', defaultBranch: 'main'},
          {identifier: 'example-org/api', name: 'api', defaultBranch: 'main'},
        ],
      },
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/repos/',
      body: [linkedRepo],
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/repos/42/platforms/',
      body: {
        platforms: [
          {
            platform: 'javascript-react',
            language: 'JavaScript',
            confidence: 'high',
            priority: 1,
            bytes: 100,
          },
        ],
      },
    });
    MockApiClient.addMockResponse({
      url: '/projects/org-slug/backend/keys/',
      body: ProjectKeysFixture(),
    });
  });

  afterEach(() => {
    MockApiClient.clearMockResponses();
  });

  it('dumps every step in order once the data loads', async () => {
    ProjectsStore.loadInitialData([
      ProjectFixture({id: '1', slug: 'frontend', firstEvent: null}),
      ProjectFixture({
        id: '2',
        slug: 'backend',
        platform: undefined,
        firstEvent: '2026-02-01T00:00:00Z',
      }),
    ]);

    render(<OnboardingChecklistWorkflow />);

    const headings = screen.getAllByRole('heading', {level: 2}).map(h => h.textContent);
    expect(headings).toEqual([
      '1. Project',
      '2. Source control',
      '3. Repo scan',
      '4. Framework',
      '5. Products',
      '6. Install',
    ]);

    const project = screen.getByRole('region', {name: 'Project'});
    expect(
      within(project).getByText('Picked from 2 projects: backend')
    ).toBeInTheDocument();
    expect(
      within(project).getByRole('button', {name: 'Ranked projects (2)'})
    ).toHaveAttribute('aria-expanded', 'false');

    const scm = screen.getByRole('region', {name: 'Source control'});
    expect(
      await within(scm).findByRole('button', {name: 'Connected (1)'})
    ).toBeInTheDocument();
    const reposToggle = await within(scm).findByRole('button', {
      name: 'Repos exposed by example-org (github): 2',
    });
    expect(within(scm).getByText(/"example-org\/api"/)).not.toBeVisible();
    await userEvent.click(reposToggle);
    expect(within(scm).getByText(/"example-org\/api"/)).toBeVisible();

    const scan = screen.getByRole('region', {name: 'Repo scan'});
    expect(
      await within(scan).findByRole('button', {name: 'example-org/web: 1 detected'})
    ).toBeInTheDocument();

    const framework = screen.getByRole('region', {name: 'Framework'});
    expect(within(framework).getByText(/"source": "repo scan"/)).toBeInTheDocument();
    expect(
      within(framework).getByText(
        'Would set the platform of backend to javascript-react.'
      )
    ).toBeInTheDocument();

    const products = screen.getByRole('region', {name: 'Products'});
    expect(within(products).getByText(/"session-replay"/)).toBeInTheDocument();
    expect(within(products).getByText(/"user-feedback"/)).toBeInTheDocument();

    const install = screen.getByRole('region', {name: 'Install'});
    expect(within(install).getByText(/sntryh_\*\*\*\*/)).toBeInTheDocument();
    expect(
      within(install).getByText('curl https://cli.sentry.dev/install/[token] | bash')
    ).toBeInTheDocument();
    expect(
      await within(install).findByRole('button', {name: /^React docs \(\d+ sections\)$/})
    ).toBeInTheDocument();
  });

  it('plans a new project when the organization has none', () => {
    ProjectsStore.loadInitialData([]);

    render(<OnboardingChecklistWorkflow />);

    const project = screen.getByRole('region', {name: 'Project'});
    expect(
      within(project).getByText('No projects. Would create one with:')
    ).toBeInTheDocument();
    expect(within(project).getByText(/"platform": "other"/)).toBeInTheDocument();
  });
});
