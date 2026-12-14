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

    // 1. Provider. Repos are not loaded until a provider is picked.
    expect(screen.getByText('Step 1 of 5')).toBeInTheDocument();
    expect(reposRequest).not.toHaveBeenCalled();
    await userEvent.click(
      await within(currentStep('Source control provider')).findByRole('button', {
        name: 'GitHub (1 connected)',
      })
    );

    // 2. Repo, from the picked provider's integrations.
    expect(screen.getByText('Step 2 of 5')).toBeInTheDocument();
    const repoStep = currentStep('Repository');
    expect(within(repoStep).getByText('Repos in example-org')).toBeInTheDocument();
    await userEvent.click(
      await within(repoStep).findByRole('button', {name: 'Pick a repo (2)'})
    );
    await userEvent.click(screen.getByRole('option', {name: 'web'}));

    // 3. Framework, offered from the scan of the picked repo.
    expect(screen.getByText('Step 3 of 5')).toBeInTheDocument();
    const frameworkStep = currentStep('Framework');
    expect(await within(frameworkStep).findByText('web: 1 detected')).toBeInTheDocument();
    expect(scanRequest).toHaveBeenCalledTimes(1);
    expect(
      within(frameworkStep).getByRole('button', {name: /^Pick from \d+ frameworks$/})
    ).toBeInTheDocument();
    await userEvent.click(within(frameworkStep).getByRole('button', {name: 'React'}));

    // 4. Products the framework supports. Error monitoring cannot be unticked.
    expect(screen.getByText('Step 4 of 5')).toBeInTheDocument();
    const productsStep = currentStep('Products');
    const errorMonitoring = within(productsStep).getByRole('checkbox', {
      name: 'error-monitoring',
    });
    expect(errorMonitoring).toBeChecked();
    expect(errorMonitoring).toBeDisabled();
    await userEvent.click(
      within(productsStep).getByRole('checkbox', {name: 'session-replay'})
    );
    await userEvent.click(within(productsStep).getByRole('button', {name: 'Submit'}));

    // 5. Install, for the project and products picked along the way.
    expect(screen.getByText('Step 5 of 5')).toBeInTheDocument();
    const installStep = currentStep('Install');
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
  });

  it('goes back to change the repo and does not scan one that is not linked', async () => {
    ProjectsStore.loadInitialData([ProjectFixture()]);

    render(<OnboardingChecklistWorkflow />);

    await userEvent.click(
      await screen.findByRole('button', {name: 'GitHub (1 connected)'})
    );
    await userEvent.click(await screen.findByRole('button', {name: 'Pick a repo (2)'}));
    await userEvent.click(screen.getByRole('option', {name: 'web'}));
    expect(await screen.findByText('web: 1 detected')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Back'}));
    const repoStep = currentStep('Repository');
    await userEvent.click(
      within(repoStep).getByRole('button', {name: 'example-org/web'})
    );
    await userEvent.click(screen.getByRole('option', {name: 'api'}));

    const frameworkStep = currentStep('Framework');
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

  it('skips the repo step when going on without source control', async () => {
    ProjectsStore.loadInitialData([ProjectFixture()]);

    render(<OnboardingChecklistWorkflow />);

    await userEvent.click(
      await screen.findByRole('button', {name: 'Continue without source control'})
    );
    expect(screen.getByText('Step 3 of 5')).toBeInTheDocument();
    expect(
      within(currentStep('Framework')).getByText(
        'No repo picked, so nothing was scanned.'
      )
    ).toBeInTheDocument();
    expect(reposRequest).not.toHaveBeenCalled();

    await userEvent.click(screen.getByRole('button', {name: 'Back'}));
    expect(screen.getByText('Step 1 of 5')).toBeInTheDocument();
  });
});
