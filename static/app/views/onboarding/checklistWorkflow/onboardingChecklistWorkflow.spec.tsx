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

/**
 * The setup overview. Narrow screens show the organization above the step
 * instead, and jsdom renders both, so queries for it look in here.
 */
function overview() {
  return screen.getByRole('complementary', {name: 'Your setup'});
}

function currentStage() {
  const setup = overview();
  return within(setup)
    .getAllByRole('listitem')
    .find(item => item.getAttribute('aria-current') === 'step');
}

/**
 * A stage in the setup list, by its title. Stages come before their tasks in
 * document order, so the first match is the stage.
 */
function stage(title: string) {
  const setup = overview();
  return within(setup)
    .getAllByRole('listitem')
    .find(item => within(item).queryByText(title) !== null);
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
          // Ranked second by the API although its priority is higher.
          {
            platform: 'bun',
            language: 'TypeScript',
            confidence: 'high',
            priority: 2,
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
    expect(
      screen.getByRole('heading', {level: 1, name: 'Connect code'})
    ).toBeInTheDocument();
    expect(screen.queryByText(/Step \d of \d/)).not.toBeInTheDocument();
    expect(currentStage()).toHaveTextContent('Connect code');
    const account = await screen.findByRole('table', {name: 'GitHub'});
    // The connected account stands in for the provider task.
    expect(currentStage()).toHaveTextContent('Connect codeGitHubSelect a repository');
    expect(within(account).getByText('example-org')).toBeInTheDocument();
    expect(
      within(screen.getByRole('main')).getByText(OrganizationFixture().name)
    ).toBeInTheDocument();
    const sidebar = screen.getByRole('complementary', {name: 'Your setup'});
    expect(within(sidebar).getByText('How we use access')).toBeInTheDocument();
    expect(
      within(sidebar).getByText('Never without your permission')
    ).toBeInTheDocument();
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
    expect(currentStage()).toHaveTextContent('Set upSelect an SDKSelect featuresInstall');
    // The finished stage keeps its picks, to show progress.
    expect(stage('Connect code')).not.toHaveAttribute('aria-current');
    expect(stage('Connect code')).toHaveTextContent('Connect codeGitHubexample-org/web');
    // The repository access lists matter only while connecting code.
    expect(
      within(screen.getByRole('complementary', {name: 'Your setup'})).queryByText(
        'How we use access'
      )
    ).not.toBeInTheDocument();
    const frameworkStep = currentStep('What’s your app built with?');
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
      within(frameworkStep).queryByRole('searchbox', {
        name: 'Search languages and frameworks',
      })
    ).not.toBeInTheDocument();
    await userEvent.click(
      within(frameworkStep).getByRole('button', {
        name: 'Not what you’re building? Pick another.',
      })
    );
    expect(
      within(frameworkStep).getByRole('searchbox', {
        name: 'Search languages and frameworks',
      })
    ).toHaveFocus();
    await userEvent.click(within(detected).getByRole('button', {name: 'React'}));
    // The picked framework takes the place of its task in the set up stage.
    expect(currentStage()).toHaveTextContent('Set upReactSelect featuresInstall');

    // Narrow screens get a short stepper instead, with the repo and SDK only.
    const progress = screen.getByRole('list', {name: 'Setup progress'});
    expect(progress).toHaveTextContent('Connect codeexample-org/webSet upReactVerify');
    expect(within(progress).getByRole('listitem', {current: 'step'})).toHaveTextContent(
      'Set up'
    );

    // Features the framework supports, as switches. Errors cannot be turned off.
    const productsStep = currentStep('What do you want to monitor?');
    const errors = within(productsStep).getByRole('checkbox', {name: /^Errors/});
    expect(errors).toHaveAttribute('aria-disabled', 'true');
    await userEvent.click(errors);
    expect(errors).toBeChecked();
    // Each card says what the feature does and how much the free plan
    // includes.
    expect(
      within(productsStep).getByRole('checkbox', {
        name: 'Session Replay Watch real user sessions to see what went wrong 50 replays / mo',
      })
    ).toBeChecked();
    await userEvent.click(
      within(productsStep).getByRole('checkbox', {name: /^Session Replay/})
    );
    // Each switch saves as it flips, with no submit.
    expect(currentStage()).not.toHaveTextContent('Session Replay');
    expect(
      within(productsStep).getByRole('checkbox', {name: /^Session Replay/})
    ).not.toBeChecked();
    // A JavaScript SDK, so it offers its `dataCollection` option.
    const userInfo = within(productsStep).getByRole('checkbox', {
      name: /^Send user info/,
    });
    expect(userInfo).toBeChecked();
    await userEvent.click(userInfo);
    await userEvent.click(within(productsStep).getByRole('button', {name: 'Continue'}));
    // The chosen features take the place of their task, without the one turned
    // off.
    expect(currentStage()).toHaveTextContent(/ReactErrors∙Tracing.*User FeedbackInstall/);
    expect(currentStage()).not.toHaveTextContent('Session Replay');

    // Set up, with the handoff code as an agent prompt or a terminal command, or
    // with the platform's own docs.
    const installStep = currentStep('Set up Sentry');
    expect(within(installStep).getByRole('radio', {name: 'Coding agent'})).toBeChecked();
    expect(installStep).toHaveTextContent(
      'Paste this prompt into your coding agent. It sets up Sentry for you.'
    );
    // The agent finishes setup on its own, so there is no Continue.
    expect(
      within(installStep).queryByRole('button', {name: 'Continue'})
    ).not.toBeInTheDocument();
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
    await userEvent.click(within(installStep).getByRole('radio', {name: 'Terminal'}));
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

    await userEvent.click(within(installStep).getByRole('radio', {name: 'Manual setup'}));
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
    // Manual setup is only the docs: no Sentry CLI section and no preamble.
    expect(
      within(installStep).queryByRole('region', {name: 'Sentry CLI'})
    ).not.toBeInTheDocument();
    expect(installStep).not.toHaveTextContent('Follow the steps');

    // Going back to the agent keeps its run.
    await userEvent.click(within(installStep).getByRole('radio', {name: 'Coding agent'}));
    expect(within(installStep).getByRole('button', {name: 'Copy prompt'})).toBeEnabled();
    expect(agentRunRequest).toHaveBeenCalledTimes(1);

    // Verify has its own step, with the docs' verify part. Only manual setup
    // has a Continue.
    await userEvent.click(within(installStep).getByRole('radio', {name: 'Manual setup'}));
    await userEvent.click(within(installStep).getByRole('button', {name: 'Continue'}));
    const verifyStep = currentStep('Send your first event');
    expect(
      await within(verifyStep).findByRole('heading', {name: 'Verify'})
    ).toBeInTheDocument();
    expect(
      within(verifyStep).queryByRole('heading', {name: 'Install'})
    ).not.toBeInTheDocument();
    expect(currentStage()).toHaveTextContent('VerifySend first event');
    // Every earlier pick is still listed.
    expect(stage('Connect code')).toHaveTextContent('Connect codeGitHubexample-org/web');
    expect(stage('Set up')).toHaveTextContent(
      /ReactErrors∙Tracing.*User FeedbackInstall/
    );
    expect(screen.getByRole('button', {name: 'Exit setup'})).toHaveAttribute(
      'href',
      '/organizations/org-slug/issues/'
    );
  });

  it('lists the main providers as buttons and the rest under More when no code is connected', async () => {
    ProjectsStore.loadInitialData([ProjectFixture()]);
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/integrations/',
      body: [],
    });

    render(<OnboardingChecklistWorkflow />);

    expect(await screen.findByRole('button', {name: 'GitHub'})).toBeInTheDocument();
    expect(currentStage()).toHaveTextContent(
      'Connect codeConnect a providerSelect a repository'
    );
    expect(screen.getByRole('region', {name: 'Why connect your code'})).toHaveTextContent(
      /lets us detect your stack/
    );
    expect(screen.getByRole('heading', {name: 'How we use access'})).toBeInTheDocument();
    expect(
      screen.getByRole('heading', {name: 'Never without your permission'})
    ).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'GitHub'})).toBeInTheDocument();
    expect(screen.queryByText('Azure DevOps')).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'More providers'}));
    expect(
      await screen.findByRole('menuitemradio', {name: 'Azure DevOps'})
    ).toBeInTheDocument();
  });

  it('edits the organization avatar from the setup overview', async () => {
    ProjectsStore.loadInitialData([ProjectFixture()]);
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/integrations/',
      body: [],
    });

    render(<OnboardingChecklistWorkflow />);
    renderGlobalModal();

    await userEvent.click(
      await within(overview()).findByRole('button', {
        name: 'Organization Name Change logo',
      })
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

    const trigger = await within(overview()).findByRole('button', {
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

    expect(await screen.findByRole('button', {name: 'GitHub'})).toBeInTheDocument();
    expect(within(overview()).getByText('Organization Name')).toBeInTheDocument();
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

    const frameworkStep = currentStep('What’s your app built with?');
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
    const frameworkStep = currentStep('What’s your app built with?');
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
        name: /^Sentry works with \d+ languages and frameworks$/,
      })
    ).toBeInTheDocument();
    expect(
      within(explainer).getByText(/Start with whichever part of your app matters most/)
    ).toBeInTheDocument();

    await userEvent.click(
      within(currentStep('What’s your app built with?')).getByRole('button', {
        name: 'Django',
      })
    );
    expect(currentStep('What do you want to monitor?')).toBeInTheDocument();
    expect(
      screen.queryByRole('region', {name: 'About frameworks'})
    ).not.toBeInTheDocument();
  });

  it('moves on to set up when continuing without code', async () => {
    ProjectsStore.loadInitialData([ProjectFixture()]);

    render(<OnboardingChecklistWorkflow />);

    await userEvent.click(
      await screen.findByRole('button', {name: 'Continue without code'})
    );
    const frameworkStep = currentStep('What’s your app built with?');
    expect(
      within(frameworkStep).getByRole('heading', {name: 'What’s your app built with?'})
    ).toBeInTheDocument();
    expect(currentStage()).toHaveTextContent('Set upSelect an SDKSelect featuresInstall');
    // The account stays connected; only the repository was skipped.
    expect(stage('Connect code')).toHaveTextContent(
      'Connect codeGitHubSelect a repositorySkipped'
    );

    // With nothing detected, the search is ready to type in.
    expect(
      within(frameworkStep).getByRole('searchbox', {
        name: 'Search languages and frameworks',
      })
    ).toHaveFocus();
    const allFrameworks = within(frameworkStep).getByRole('table', {name: 'Frameworks'});
    expect(within(allFrameworks).getByText('Popular')).toBeInTheDocument();
    expect(
      within(allFrameworks).getByRole('button', {name: 'Django'})
    ).toBeInTheDocument();
    await userEvent.type(
      within(frameworkStep).getByRole('searchbox', {
        name: 'Search languages and frameworks',
      }),
      'Django'
    );
    expect(
      within(allFrameworks).queryByRole('button', {name: 'React'})
    ).not.toBeInTheDocument();
    await userEvent.click(within(allFrameworks).getByRole('button', {name: 'Django'}));
    // The Python SDK has no `dataCollection` option.
    expect(
      within(currentStep('What do you want to monitor?')).queryByRole('checkbox', {
        name: /^Send user info/,
      })
    ).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Back'}));
    await userEvent.click(screen.getByRole('button', {name: 'Back'}));
    expect(currentStep('Connect code')).toBeInTheDocument();
  });
});
