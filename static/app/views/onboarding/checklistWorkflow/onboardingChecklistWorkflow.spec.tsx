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
  externalId: '100',
  provider: {id: 'integrations:github', name: 'GitHub'},
});

function currentStep(title: string) {
  return screen.getByRole('region', {name: title});
}

function currentStage() {
  const setup = screen.getByRole('complementary', {name: 'Your setup'});
  return within(setup)
    .getAllByRole('listitem')
    .find(item => item.getAttribute('aria-current') === 'step');
}

describe('OnboardingChecklistWorkflow', () => {
  let reposRequest: jest.Mock;
  let scanRequest: jest.Mock;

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
    reposRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/integrations/7/repos/',
      body: {
        repos: [
          {identifier: 'example-org/web', name: 'web', externalId: '100'},
          {identifier: 'example-org/api', name: 'api', externalId: '101'},
        ],
      },
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/repos/',
      body: [linkedRepo],
    });
    scanRequest = MockApiClient.addMockResponse({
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

  it('steps from provider to install, each pick shaping the next step', async () => {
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

    // Connect code: pick a provider. Repos are not loaded until then.
    expect(screen.getByText('Step 1 of 3')).toBeInTheDocument();
    expect(currentStage()).toHaveTextContent('Connect code');
    expect(reposRequest).not.toHaveBeenCalled();
    await userEvent.click(
      await within(currentStep('Connect code')).findByRole('radio', {name: /GitHub/})
    );

    // Connect code: pick a repo from the provider's integrations.
    expect(screen.getByText('Step 1 of 3')).toBeInTheDocument();
    const repoStep = currentStep('Choose a repository');
    expect(within(repoStep).getByText('GitHub • example-org')).toBeInTheDocument();
    expect(await screen.findByText('2 visible to Sentry')).toBeInTheDocument();
    await userEvent.click(within(repoStep).getByRole('radio', {name: 'example-org/web'}));

    // Set up Sentry: frameworks offered from the scan of the picked repo.
    expect(screen.getByText('Step 2 of 3')).toBeInTheDocument();
    expect(currentStage()).toHaveTextContent('Set up Sentry');
    expect(screen.getByText('GitHub • example-org/web')).toBeInTheDocument();
    const frameworkStep = currentStep('Choose a framework');
    expect(await within(frameworkStep).findByText('web: 1 detected')).toBeInTheDocument();
    expect(scanRequest).toHaveBeenCalledTimes(1);
    expect(
      within(frameworkStep).getByRole('button', {name: /^Pick from \d+ frameworks$/})
    ).toBeInTheDocument();
    await userEvent.click(within(frameworkStep).getByRole('button', {name: 'React'}));

    // Products the framework supports. Error monitoring cannot be unticked.
    const productsStep = currentStep('Choose products');
    const errorMonitoring = within(productsStep).getByRole('checkbox', {
      name: 'error-monitoring',
    });
    expect(errorMonitoring).toBeChecked();
    expect(errorMonitoring).toBeDisabled();
    await userEvent.click(
      within(productsStep).getByRole('checkbox', {name: 'session-replay'})
    );
    await userEvent.click(within(productsStep).getByRole('button', {name: 'Submit'}));

    // Install, for the project and products picked along the way.
    const installStep = currentStep('Set up Sentry');
    expect(
      within(installStep).getByText(
        'Would use backend and set its platform to javascript-react.'
      )
    ).toBeInTheDocument();
    expect(within(installStep).getByText(/"user-feedback"/)).toBeInTheDocument();
    expect(within(installStep).queryByText(/"session-replay"/)).not.toBeInTheDocument();
    expect(within(installStep).getByText(/sntryh_\*\*\*\*/)).toBeInTheDocument();
    expect(
      within(installStep).getByText('curl https://cli.sentry.dev/install/[token] | bash')
    ).toBeInTheDocument();
    expect(
      await within(installStep).findByRole('button', {
        name: /^React docs \(\d+ sections\)$/,
      })
    ).toBeInTheDocument();
    expect(screen.getByRole('link', {name: 'Just need a DSN'})).toHaveAttribute(
      'href',
      '/settings/org-slug/projects/backend/keys/'
    );
  });

  it('searches repos, and does not scan one that is not linked', async () => {
    ProjectsStore.loadInitialData([ProjectFixture()]);

    render(<OnboardingChecklistWorkflow />);

    await userEvent.click(await screen.findByRole('radio', {name: /GitHub/}));
    await userEvent.click(await screen.findByRole('radio', {name: 'example-org/web'}));
    expect(await screen.findByText('web: 1 detected')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Back'}));
    const repoStep = currentStep('Choose a repository');
    expect(within(repoStep).getByRole('radio', {name: 'example-org/web'})).toBeChecked();
    await userEvent.type(
      within(repoStep).getByRole('textbox', {name: 'Search repositories'}),
      'api'
    );
    expect(
      within(repoStep).queryByRole('radio', {name: 'example-org/web'})
    ).not.toBeInTheDocument();
    await userEvent.click(within(repoStep).getByRole('radio', {name: 'example-org/api'}));

    const frameworkStep = currentStep('Choose a framework');
    expect(
      await within(frameworkStep).findByText(
        'api is not linked to Sentry yet. Linking it is a write, so it is not scanned here.'
      )
    ).toBeInTheDocument();
    expect(
      within(frameworkStep).queryByText('Detected in the repo')
    ).not.toBeInTheDocument();
    expect(scanRequest).toHaveBeenCalledTimes(1);
  });

  it('marks code as skipped when continuing without a repo', async () => {
    ProjectsStore.loadInitialData([ProjectFixture()]);

    render(<OnboardingChecklistWorkflow />);

    await userEvent.click(await screen.findByRole('radio', {name: /GitHub/}));
    await userEvent.click(
      await screen.findByRole('button', {name: 'Continue without code'})
    );
    expect(
      within(currentStep('Choose a framework')).getByText(
        'No repo picked, so nothing was scanned.'
      )
    ).toBeInTheDocument();
    expect(screen.getByText('Skipped')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Back'}));
    expect(currentStep('Choose a repository')).toBeInTheDocument();
  });
});
