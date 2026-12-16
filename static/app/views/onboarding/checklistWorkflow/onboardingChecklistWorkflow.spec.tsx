import {AgenticProgressRunFixture} from 'sentry-fixture/agenticProgressRun';
import {GitHubIntegrationProviderFixture} from 'sentry-fixture/githubIntegrationProvider';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {OrganizationIntegrationsFixture} from 'sentry-fixture/organizationIntegrations';
import {ProjectFixture} from 'sentry-fixture/project';
import {ProjectKeysFixture} from 'sentry-fixture/projectKeys';
import {RepositoryFixture} from 'sentry-fixture/repository';

import {
  act,
  render,
  renderGlobalModal,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

import {ProjectsStore} from 'sentry/stores/projectsStore';
import {mockElementSize} from 'sentry/utils/fixtures/virtualization';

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

// More repos than fit in the virtual table's window. Rows sort by name, so the
// workers come after `web` and the last of them are out of view.
const exampleOrgRepos = [
  {identifier: 'example-org/web', name: 'web', externalId: '100'},
  {identifier: 'example-org/api', name: 'api', externalId: '101'},
  ...Array.from({length: 10}, (_, index) => ({
    identifier: `example-org/worker-${index + 10}`,
    name: `worker-${index + 10}`,
    externalId: String(200 + index),
  })),
];

function currentStep(title: string) {
  return screen.getByRole('region', {name: title});
}

// The state icon of each task in a stage, in order.
function taskStates(stage: HTMLElement | undefined) {
  return within(stage!)
    .getAllByRole('img')
    .map(icon => icon.getAttribute('aria-label'));
}

function currentStage() {
  const setup = screen.getByRole('complementary', {name: 'Your setup'});
  return within(setup)
    .getAllByRole('listitem')
    .find(item => item.getAttribute('aria-current') === 'step');
}

describe('OnboardingChecklistWorkflow', () => {
  let agentRunRequest: jest.Mock;
  let scanRequest: jest.Mock;

  beforeEach(() => {
    ProjectsStore.reset();
    mockElementSize({width: 600, height: 400});
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/config/integrations/',
      body: {
        providers: [
          GitHubIntegrationProviderFixture(),
          {
            ...GitHubIntegrationProviderFixture(),
            key: 'vsts',
            slug: 'vsts',
            name: 'Azure DevOps',
          },
        ],
      },
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/integrations/',
      body: [githubIntegration],
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/integrations/7/repos/',
      body: {repos: exampleOrgRepos},
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/repos/',
      body: [linkedRepo],
    });
    MockApiClient.addMockResponse({url: '/organizations/org-slug/sdks/', body: {}});
    agentRunRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/onboarding/agent/runs/',
      method: 'POST',
      body: AgenticProgressRunFixture(),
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
            paths: ['packages/app'],
          },
          {
            platform: 'bun',
            language: 'TypeScript',
            confidence: 'high',
            priority: 1,
            bytes: 100,
            paths: ['packages/runtime-host', 'packages/launcher'],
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

  it('steps from a connected repo to install, each pick shaping the next step', async () => {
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

    // Connect code: the connected account lists its repos.
    expect(screen.getByText('Step 1 of 3')).toBeInTheDocument();
    expect(currentStage()).toHaveTextContent('Connect code');
    const account = await screen.findByRole('table', {name: 'GitHub'});
    expect(currentStage()).toHaveTextContent('Connect codePick a provider');
    expect(within(account).getByText('example-org')).toBeInTheDocument();
    expect(currentStep('Connect code')).toHaveTextContent('Connect codeStep 1 of 3');
    expect(
      within(screen.getByRole('complementary', {name: 'Your setup'})).getByText(
        OrganizationFixture().name
      )
    ).toBeInTheDocument();
    expect(
      within(currentStep('Connect code')).getByRole('link', {name: 'Suspect Commits'})
    ).toHaveAttribute('href', 'https://docs.sentry.io/product/issues/suspect-commits/');
    const sidebar = screen.getByRole('complementary', {name: 'Your setup'});
    expect(
      within(sidebar).getByText('How we use repository access:')
    ).toBeInTheDocument();
    expect(within(sidebar).getByText('We will never:')).toBeInTheDocument();
    expect(within(account).getByText('12 repositories')).toBeInTheDocument();
    // Rows outside the scroll window are not rendered.
    expect(
      within(account).queryByRole('button', {name: 'example-org/worker-19'})
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole('button', {name: 'Connect new provider'})
    ).toBeInTheDocument();
    await userEvent.click(within(account).getByRole('button', {name: 'example-org/web'}));

    // Set up Sentry: frameworks offered from the scan of the picked repo.
    expect(screen.getByText('Step 2 of 3')).toBeInTheDocument();
    expect(currentStage()).toHaveTextContent('Set up SentryPick a framework');
    expect(screen.getByText('GitHub • example-org/web')).toBeInTheDocument();
    // The repository access lists matter only while connecting code.
    expect(
      within(screen.getByRole('complementary', {name: 'Your setup'})).queryByText(
        'How we use repository access:'
      )
    ).not.toBeInTheDocument();
    const frameworkStep = currentStep('Choose a framework');
    const detected = await within(frameworkStep).findByRole('table', {
      name: 'Frameworks detected in example-org/web',
    });
    expect(await within(detected).findByText('2 frameworks')).toBeInTheDocument();
    // One row for each framework, with the folders it was found in.
    const rows = within(detected).getAllByRole('button');
    expect(rows.map(row => row.getAttribute('aria-label'))).toEqual(['React', 'Bun']);
    expect(rows[0]).toHaveAccessibleDescription('Found in packages/app/');
    expect(rows[1]).toHaveAccessibleDescription(
      'Found in packages/launcher/, packages/runtime-host/'
    );
    expect(detected).toHaveTextContent('Detected from example-org/web');
    expect(scanRequest).toHaveBeenCalledTimes(1);
    // The full list waits behind a link while detection offers frameworks.
    expect(
      within(frameworkStep).queryByRole('searchbox', {name: 'Filter frameworks'})
    ).not.toBeInTheDocument();
    await userEvent.click(
      within(frameworkStep).getByRole('button', {
        name: 'Not what you’re building? Pick another.',
      })
    );
    expect(
      within(frameworkStep).getByRole('searchbox', {name: 'Filter frameworks'})
    ).toHaveFocus();
    await userEvent.click(within(detected).getByRole('button', {name: 'React'}));
    // The picked framework shows under the set up stage.
    expect(currentStage()).toHaveTextContent('Set up SentryReactChoose features');
    expect(taskStates(currentStage())).toEqual(['Done', 'In progress', 'To do']);

    // Features the framework supports, as cards. Errors cannot be unticked.
    const productsStep = currentStep('Choose features');
    expect(within(productsStep).getByText(/unlimited trial/)).toBeInTheDocument();
    const errors = within(productsStep).getByRole('checkbox', {name: /^Errors/});
    expect(errors).toHaveAttribute('aria-disabled', 'true');
    await userEvent.click(errors);
    expect(errors).toBeChecked();
    expect(
      within(productsStep).getByRole('checkbox', {
        name: /Watch real user sessions to see what went wrong/,
      })
    ).toBeChecked();
    await userEvent.click(
      within(productsStep).getByRole('checkbox', {name: /^Session Replay/})
    );
    // A JavaScript SDK, so it offers its `dataCollection` option.
    const userInfo = within(productsStep).getByRole('checkbox', {
      name: /^Send user info/,
    });
    expect(userInfo).toBeChecked();
    await userEvent.click(userInfo);
    await userEvent.click(within(productsStep).getByRole('button', {name: 'Submit'}));
    expect(taskStates(currentStage())).toEqual(['Done', 'Done', 'In progress']);
    // The chosen features replace "Choose features", without the unticked one.
    expect(currentStage()).toHaveTextContent(/Errors, Tracing.*User Feedback/);
    expect(currentStage()).not.toHaveTextContent('Session Replay');
    expect(currentStage()).not.toHaveTextContent('Choose features');

    // Set up, with the handoff code as an agent prompt or a terminal command, or
    // with the platform's own docs.
    const installStep = currentStep('Set up Sentry');
    expect(within(installStep).getByRole('tab', {name: 'Coding agent'})).toHaveAttribute(
      'aria-selected',
      'true'
    );
    // The handoff code needs a run, so copying waits for it.
    await waitFor(() =>
      expect(within(installStep).getByRole('button', {name: 'Copy prompt'})).toBeEnabled()
    );
    expect(installStep).toHaveTextContent(
      'Read and follow https://sentry-jest-tests.example.com/agent-handoff.md verbatim. Your handoff code is sntryh_****.'
    );
    expect(agentRunRequest).toHaveBeenCalledTimes(1);

    const mint = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/agent-handoff/prompts/',
      method: 'POST',
      body: {
        code: 'sntryh_example',
        handoffId: 'a'.repeat(32),
        expiresAt: new Date(Date.now() + 300_000).toISOString(),
      },
    });
    const write = jest.fn().mockResolvedValue(undefined);
    class TestClipboardItem {
      constructor(public data: Record<string, Promise<Blob>>) {}
    }
    Object.assign(globalThis, {ClipboardItem: TestClipboardItem});
    Object.assign(navigator, {clipboard: {write}});
    await userEvent.click(within(installStep).getByRole('tab', {name: 'Terminal'}));
    expect(installStep).toHaveTextContent(
      'curl -fsSL https://cli.sentry.dev/install | SENTRY_HOST=https://sentry-jest-tests.example.com SENTRY_HANDOFF=sntryh_**** bash'
    );
    await userEvent.click(
      within(installStep).getByRole('button', {name: 'Copy command'})
    );
    await waitFor(() => expect(write).toHaveBeenCalledTimes(1));
    expect(mint).toHaveBeenCalledWith(
      '/organizations/org-slug/agent-handoff/prompts/',
      expect.objectContaining({
        data: {context: {runId: AgenticProgressRunFixture().runId}, flow: 'onboarding'},
      })
    );
    const item = write.mock.calls[0]![0][0] as TestClipboardItem;
    await expect(item.data['text/plain']!.then(blob => blob.text())).resolves.toBe(
      'curl -fsSL https://cli.sentry.dev/install | SENTRY_HOST=https://sentry-jest-tests.example.com SENTRY_HANDOFF=sntryh_example bash'
    );
    Reflect.deleteProperty(navigator, 'clipboard');
    Reflect.deleteProperty(globalThis, 'ClipboardItem');

    await userEvent.click(within(installStep).getByRole('tab', {name: 'Manual setup'}));
    expect(
      await within(installStep).findByRole('heading', {name: 'Install'})
    ).toBeInTheDocument();
    expect(
      within(installStep).getByRole('heading', {name: 'Configure SDK'})
    ).toBeInTheDocument();
    // Verify is the next step, and the optional sections are left out.
    expect(
      within(installStep).queryByRole('heading', {name: 'Verify'})
    ).not.toBeInTheDocument();
    expect(installStep).not.toHaveTextContent(/Optional\)/);
    // The features were picked a step earlier, so the docs do not ask again.
    expect(
      within(installStep).queryByRole('checkbox', {name: /Session Replay/})
    ).not.toBeInTheDocument();
    // The CLI on its own, with no handoff code, is part of the manual setup.
    const cli = within(installStep).getByRole('region', {name: 'Sentry CLI'});
    expect(
      within(cli).getByText('curl https://cli.sentry.dev/install -fsS | bash')
    ).toBeInTheDocument();
    expect(within(cli).getByText('sentry auth login')).toBeInTheDocument();

    // Going back to the agent keeps its run.
    await userEvent.click(within(installStep).getByRole('tab', {name: 'Coding agent'}));
    expect(within(installStep).getByRole('button', {name: 'Copy prompt'})).toBeEnabled();
    expect(agentRunRequest).toHaveBeenCalledTimes(1);

    // Verify has its own step, with the docs' verify part.
    await userEvent.click(within(installStep).getByRole('button', {name: 'Continue'}));
    const verifyStep = currentStep('Send your first event');
    expect(
      await within(verifyStep).findByRole('heading', {name: 'Verify'})
    ).toBeInTheDocument();
    expect(
      within(verifyStep).queryByRole('heading', {name: 'Install'})
    ).not.toBeInTheDocument();
    expect(taskStates(currentStage())).toEqual(['In progress']);
    expect(screen.getByRole('link', {name: 'Just need a DSN'})).toHaveAttribute(
      'href',
      '/settings/org-slug/projects/backend/keys/'
    );
  });

  it('lists the main providers as buttons and the rest under More when no code is connected', async () => {
    ProjectsStore.loadInitialData([ProjectFixture()]);
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/integrations/',
      body: [],
    });

    render(<OnboardingChecklistWorkflow />);

    expect(await screen.findByText('Connect a provider')).toBeInTheDocument();
    expect(currentStage()).toHaveTextContent('Connect codeAdd a provider');
    expect(screen.getByRole('region', {name: 'Why connect your code'})).toHaveTextContent(
      /so the next step can suggest what to set up/
    );
    expect(
      screen.getByRole('heading', {name: 'How we use repository access:'})
    ).toBeInTheDocument();
    expect(screen.getByRole('heading', {name: 'We will never:'})).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'GitHub'})).toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'Azure DevOps'})).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'More providers'}));
    expect(screen.getByRole('menuitemradio', {name: 'Azure DevOps'})).toBeInTheDocument();
  });

  it('edits the organization avatar from the sidebar', async () => {
    ProjectsStore.loadInitialData([ProjectFixture()]);
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/integrations/',
      body: [],
    });

    render(<OnboardingChecklistWorkflow />);
    renderGlobalModal();

    await userEvent.click(
      await screen.findByRole('button', {name: 'Organization Name Change logo'})
    );
    const modal = await screen.findByRole('dialog');
    expect(
      within(modal).getByRole('heading', {name: 'Organization avatar'})
    ).toBeInTheDocument();
    expect(
      within(modal).getByText(
        'Your logo shows across Sentry for everyone in Organization Name. Adding one is optional: the initials work fine until you do.'
      )
    ).toBeInTheDocument();
    expect(within(modal).getByRole('radio', {name: 'Upload an image'})).toBeEnabled();
    expect(within(modal).getByRole('button', {name: 'Save Avatar'})).toBeInTheDocument();
  });

  it('opens the organization avatar modal from the keyboard', async () => {
    ProjectsStore.loadInitialData([ProjectFixture()]);
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/integrations/',
      body: [],
    });

    render(<OnboardingChecklistWorkflow />);
    renderGlobalModal();

    const trigger = await screen.findByRole('button', {
      name: 'Organization Name Change logo',
    });
    act(() => trigger.focus());
    await userEvent.keyboard('{Enter}');
    expect(await screen.findByRole('dialog')).toBeInTheDocument();
  });

  it('shows the organization name without a change logo button to members without org:write', async () => {
    ProjectsStore.loadInitialData([ProjectFixture()]);
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/integrations/',
      body: [],
    });

    render(<OnboardingChecklistWorkflow />, {
      organization: OrganizationFixture({access: ['org:read']}),
    });

    expect(await screen.findByText('Connect a provider')).toBeInTheDocument();
    expect(screen.getByText('Organization Name')).toBeInTheDocument();
    expect(screen.queryByText('Change logo')).not.toBeInTheDocument();
  });

  it('folds every provider into one menu when code is connected', async () => {
    ProjectsStore.loadInitialData([ProjectFixture()]);

    render(<OnboardingChecklistWorkflow />);

    await screen.findByRole('table', {name: 'GitHub'});
    expect(screen.queryByRole('button', {name: 'GitHub'})).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Connect new provider'}));
    expect(screen.getByRole('menuitemradio', {name: 'GitHub'})).toBeInTheDocument();
    expect(screen.getByRole('menuitemradio', {name: 'Azure DevOps'})).toBeInTheDocument();
  });

  it('explains that a code connection lost access, and offers the next steps', async () => {
    ProjectsStore.loadInitialData([ProjectFixture()]);
    const failedRepos = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/integrations/7/repos/',
      statusCode: 400,
      body: {detail: 'The host is not reachable.'},
    });

    render(<OnboardingChecklistWorkflow />);

    const account = await screen.findByRole('table', {name: 'GitHub'});
    expect(
      await within(account).findByText(
        'Sentry has lost access to this account, so it cannot use these repos to set up the SDK in the next step.'
      )
    ).toBeInTheDocument();
    expect(within(account).getByText('No access')).toBeInTheDocument();
    await userEvent.hover(within(account).getByLabelText('More information'));
    expect(await screen.findByText('The host is not reachable.')).toBeInTheDocument();
    expect(within(account).getByRole('link', {name: 'its settings'})).toHaveAttribute(
      'href',
      '/settings/org-slug/integrations/github/7/'
    );

    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/integrations/7/repos/',
      body: {repos: exampleOrgRepos},
    });
    await userEvent.click(within(account).getByRole('button', {name: 'Try again'}));
    expect(
      await within(account).findByRole('button', {name: 'example-org/web'})
    ).toBeInTheDocument();
    expect(within(account).getByText('12 repositories')).toBeInTheDocument();
    expect(failedRepos).toHaveBeenCalledTimes(1);
  });

  it('searches repos, and does not scan a repo that is not linked', async () => {
    ProjectsStore.loadInitialData([ProjectFixture()]);

    render(<OnboardingChecklistWorkflow />);

    const account = await screen.findByRole('table', {name: 'GitHub'});
    await userEvent.type(
      screen.getByRole('searchbox', {name: 'Search repositories'}),
      'api'
    );
    expect(
      within(account).queryByRole('button', {name: 'example-org/web'})
    ).not.toBeInTheDocument();
    await userEvent.click(within(account).getByRole('button', {name: 'example-org/api'}));

    const frameworkStep = currentStep('Choose a framework');
    expect(
      await within(frameworkStep).findByText(
        'api is not linked to Sentry yet. Linking it is a write, so it is not scanned here.'
      )
    ).toBeInTheDocument();
    expect(
      within(frameworkStep).queryByRole('table', {name: /^Frameworks detected in/})
    ).not.toBeInTheDocument();
    expect(scanRequest).not.toHaveBeenCalled();

    await userEvent.click(screen.getByRole('button', {name: 'Back'}));
    expect(
      within(await screen.findByRole('table', {name: 'GitHub'})).getByRole('button', {
        name: 'example-org/api',
        current: true,
      })
    ).toBeInTheDocument();
  });

  it('holds the place of the detected frameworks while the repo is scanned', async () => {
    ProjectsStore.loadInitialData([ProjectFixture()]);
    let finishScan = () => {};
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
      asyncDelay: new Promise<void>(resolve => {
        finishScan = resolve;
      }),
    });

    render(<OnboardingChecklistWorkflow />);

    const account = await screen.findByRole('table', {name: 'GitHub'});
    await userEvent.click(
      await within(account).findByRole('button', {name: 'example-org/web'})
    );
    const frameworkStep = currentStep('Choose a framework');
    const detected = await within(frameworkStep).findByRole('table', {
      name: 'Frameworks detected in example-org/web',
    });
    expect(detected).toHaveAttribute('aria-busy', 'true');
    expect(within(detected).getByText('Scanning')).toBeInTheDocument();

    finishScan();
    expect(
      await within(detected).findByRole('button', {name: 'React'})
    ).toBeInTheDocument();
    expect(detected).toHaveAttribute('aria-busy', 'false');
    expect(within(detected).queryByText('Scanning')).not.toBeInTheDocument();
  });

  it('explains the framework step in the sidebar, and only that step', async () => {
    ProjectsStore.loadInitialData([ProjectFixture()]);

    render(<OnboardingChecklistWorkflow />);

    const continueButton = await screen.findByRole('button', {
      name: 'Continue without code',
    });
    expect(
      screen.queryByRole('region', {name: 'About frameworks'})
    ).not.toBeInTheDocument();

    await userEvent.click(continueButton);
    const explainer = screen.getByRole('region', {name: 'About frameworks'});
    expect(
      within(explainer).getByRole('heading', {
        name: /^Sentry hooks into \d+ languages and frameworks$/,
      })
    ).toBeInTheDocument();
    expect(
      within(explainer).getByText('What do you want to set up first?')
    ).toBeInTheDocument();

    await userEvent.click(
      within(currentStep('Choose a framework')).getByRole('button', {name: 'Django'})
    );
    expect(currentStep('Choose features')).toBeInTheDocument();
    expect(
      screen.queryByRole('region', {name: 'About frameworks'})
    ).not.toBeInTheDocument();
  });

  it('marks code as skipped when continuing without it', async () => {
    ProjectsStore.loadInitialData([ProjectFixture()]);

    render(<OnboardingChecklistWorkflow />);

    await userEvent.click(
      await screen.findByRole('button', {name: 'Continue without code'})
    );
    const frameworkStep = currentStep('Choose a framework');
    expect(
      within(frameworkStep).getByRole('heading', {name: 'What’s your app built with?'})
    ).toBeInTheDocument();
    expect(screen.getByText('Skipped')).toBeInTheDocument();

    const allFrameworks = within(frameworkStep).getByRole('table', {name: 'Frameworks'});
    expect(within(allFrameworks).getByText('Popular')).toBeInTheDocument();
    expect(
      within(allFrameworks).getByRole('button', {name: 'Django'})
    ).toBeInTheDocument();
    await userEvent.type(
      within(frameworkStep).getByRole('searchbox', {name: 'Filter frameworks'}),
      'Django'
    );
    expect(
      within(allFrameworks).queryByRole('button', {name: 'React'})
    ).not.toBeInTheDocument();
    await userEvent.click(within(allFrameworks).getByRole('button', {name: 'Django'}));
    // The Python SDK has no `dataCollection` option.
    expect(
      within(currentStep('Choose features')).queryByRole('checkbox', {
        name: /^Send user info/,
      })
    ).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Back'}));
    await userEvent.click(screen.getByRole('button', {name: 'Back'}));
    expect(currentStep('Connect code')).toBeInTheDocument();
  });
});
