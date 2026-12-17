import {OrganizationFixture} from 'sentry-fixture/organization';
import {PageFiltersFixture} from 'sentry-fixture/pageFilters';
import {ProjectFixture} from 'sentry-fixture/project';
import {ProjectKeysFixture} from 'sentry-fixture/projectKeys';

import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';
import {textWithMarkupMatcher} from 'sentry-test/utils';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import type {PlatformKey} from 'sentry/types/platform';

import {AI_AGENTS_GETTING_STARTED_DOCS_LINK} from './utils/docsLinks';
import {AgentTracingEmptyState} from './agentTracingEmptyState';

function setupProject(platform: PlatformKey) {
  const organization = OrganizationFixture();
  const project = ProjectFixture({platform, firstTransactionEvent: false});

  ProjectsStore.loadInitialData([project]);
  PageFiltersStore.onInitializeUrlState(
    PageFiltersFixture({projects: [Number(project.id)]}),
    false
  );

  MockApiClient.addMockResponse({
    url: `/projects/${organization.slug}/${project.slug}/keys/`,
    body: ProjectKeysFixture(),
  });
  MockApiClient.addMockResponse({
    url: `/organizations/${organization.slug}/sdks/`,
    body: {},
  });
  MockApiClient.addMockResponse({
    url: `/organizations/${organization.slug}/sdk-updates/`,
    body: [],
  });
  // The footer waits for the first AI span or conversation via a spans query.
  MockApiClient.addMockResponse({
    url: `/organizations/${organization.slug}/events/`,
    body: {data: []},
  });

  return {organization, project};
}

describe('AgentTracingEmptyState manual setup', () => {
  afterEach(() => {
    MockApiClient.clearMockResponses();
  });

  async function renderManualSetup(options: Parameters<typeof render>[1]) {
    render(<AgentTracingEmptyState surface="overview" />, options);
    await userEvent.click(await screen.findByRole('radio', {name: 'Manually'}));
  }

  it('defaults a Node project to the Node target and installs @sentry/node', async () => {
    const {organization} = setupProject('node');

    await renderManualSetup({organization});

    // The deployment-target selector renders alongside the integration selector
    expect(await screen.findByRole('button', {name: 'Node'})).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Vercel AI SDK'})).toBeInTheDocument();
    expect(
      (await screen.findAllByText(textWithMarkupMatcher(/npm install @sentry\/node/)))
        .length
    ).toBeGreaterThan(0);
  });

  it('checks the SDK version of the selected Pi Durable runtime', async () => {
    const {organization, project} = setupProject('node-pi-durable');
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/sdk-updates/`,
      body: [
        {projectId: project.id, sdkName: 'sentry.javascript.bun', sdkVersion: '10.0.0'},
      ],
    });

    await renderManualSetup({organization});
    await userEvent.click(await screen.findByRole('button', {name: 'Node'}));
    await userEvent.click(await screen.findByRole('option', {name: 'Bun'}));

    expect(
      await screen.findByText(
        textWithMarkupMatcher(
          'Your @sentry/bun version is below the minimum required for agent monitoring. Update to 11.6.0 or later.'
        )
      )
    ).toBeInTheDocument();
  });

  it("keeps checking a framework project's own SDK when the integration pins another runtime", async () => {
    const {organization, project} = setupProject('javascript-nextjs');
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/sdk-updates/`,
      body: [
        {projectId: project.id, sdkName: 'sentry.javascript.nextjs', sdkVersion: '7.0.0'},
      ],
    });

    await renderManualSetup({organization});
    await userEvent.click(await screen.findByRole('button', {name: 'Vercel AI SDK'}));
    await userEvent.click(await screen.findByRole('option', {name: 'Workers AI'}));

    expect(
      await screen.findByText(
        textWithMarkupMatcher(
          /Your @sentry\/nextjs version is below the minimum required for agent monitoring/
        )
      )
    ).toBeInTheDocument();
  });

  it('shows only a docs link, with no agent prompt, for an unsupported platform', async () => {
    const {organization} = setupProject('javascript');

    render(<AgentTracingEmptyState surface="overview" />, {organization});

    expect(
      await screen.findByText(
        /Auto instrumentation of AI Agents is not available for your Browser JavaScript project/
      )
    ).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Go to Documentation'})).toHaveAttribute(
      'href',
      'https://docs.sentry.io/platforms/javascript/guides/node/agent-tracing/manual-instrumentation/'
    );
    expect(
      screen.queryByRole('radio', {name: 'Using my coding agent'})
    ).not.toBeInTheDocument();
    expect(
      screen.queryByText("Waiting for this project's first agent events")
    ).not.toBeInTheDocument();
  });

  it('keeps the agent prompt for a project with no known platform', async () => {
    const {organization} = setupProject('other');

    render(<AgentTracingEmptyState surface="overview" />, {organization});

    expect(
      await screen.findByRole('radio', {name: 'Using my coding agent'})
    ).toBeChecked();
  });

  it('links to the docs when the project has no DSN', async () => {
    const {organization, project} = setupProject('node');
    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/keys/`,
      body: [],
    });

    render(<AgentTracingEmptyState surface="overview" />, {organization});
    await userEvent.click(await screen.findByRole('radio', {name: 'Manually'}));

    expect(
      await screen.findByText(/The agent tracing setup steps aren't available/)
    ).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Go to Documentation'})).toHaveAttribute(
      'href',
      AI_AGENTS_GETTING_STARTED_DOCS_LINK
    );
  });

  it('offers to view agent tracing once the first agent events arrive', async () => {
    const {organization} = setupProject('node');
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/`,
      body: {data: [{id: '1'}]},
    });

    render(<AgentTracingEmptyState surface="overview" />, {organization});

    expect(
      await screen.findByText("We've received this project's first agent events!")
    ).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'View Agent Tracing'})).toBeInTheDocument();
  });

  it('prefers a supported project over a selected browser project', async () => {
    const {organization, project} = setupProject('javascript-nextjs');
    const browserProject = ProjectFixture({
      id: '100',
      slug: 'browser-project',
      platform: 'javascript',
    });
    ProjectsStore.loadInitialData([browserProject, project]);
    PageFiltersStore.onInitializeUrlState(
      PageFiltersFixture({projects: [Number(browserProject.id), Number(project.id)]}),
      false
    );

    await renderManualSetup({organization});

    expect(await screen.findByText(project.slug)).toBeInTheDocument();
    expect(screen.queryByText(browserProject.slug)).not.toBeInTheDocument();
  });

  it.each([
    ['node-mastra', 'Mastra', /@mastra\/observability/],
    ['node-flue', 'Flue', /flue add tooling sentry/],
    ['node-eve', 'Eve', /Install the Sentry Node SDK in your Eve project/],
    [
      'node-pi-durable',
      'Pi Durable',
      /Install the Sentry Node SDK in your Pi Durable project/,
    ],
  ] as const)(
    'uses the %s project integration without showing a selector',
    async (platform, integration, setupCode) => {
      const {organization} = setupProject(platform);

      await renderManualSetup({organization});

      expect(
        (await screen.findAllByText(textWithMarkupMatcher(setupCode))).length
      ).toBeGreaterThan(0);
      expect(screen.queryByRole('button', {name: integration})).not.toBeInTheDocument();
    }
  );

  it.each(['node-mastra', 'node-flue', 'node-eve', 'node-pi-durable'] as const)(
    'hides generic Conversations guidance for %s projects',
    async platform => {
      const {organization} = setupProject(platform);

      await renderManualSetup({organization});

      expect(await screen.findByText('Install Sentry')).toBeInTheDocument();
      expect(screen.queryByRole('link', {name: 'Conversations'})).not.toBeInTheDocument();
    }
  );

  it('ignores integration and deployment query overrides for framework projects', async () => {
    const {organization} = setupProject('node-eve');

    await renderManualSetup({
      organization,
      initialRouterConfig: {
        location: {
          pathname: '/',
          query: {integration: 'openai', deploymentTarget: 'cloudflare'},
        },
      },
    });

    expect(
      (
        await screen.findAllByText(
          textWithMarkupMatcher(/Install the Sentry Node SDK in your Eve project/)
        )
      ).length
    ).toBeGreaterThan(0);
    expect(screen.queryByRole('button', {name: 'OpenAI SDK'})).not.toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'Cloudflare'})).not.toBeInTheDocument();
  });

  it('pins Cloudflare Workers projects to the Cloudflare runtime with no Node toggle', async () => {
    const {organization} = setupProject('node-cloudflare-workers');

    await renderManualSetup({organization});

    // Cloudflare install instructions render...
    expect(
      (
        await screen.findAllByText(
          textWithMarkupMatcher(/npm install @sentry\/cloudflare/)
        )
      ).length
    ).toBeGreaterThan(0);
    // ...but there is no Node/Cloudflare deployment selector (it's always Cloudflare)
    expect(screen.queryByRole('button', {name: 'Node'})).not.toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'Cloudflare'})).not.toBeInTheDocument();
  });

  it('does not show the deployment selector for Cloudflare Pages', async () => {
    const {organization} = setupProject('node-cloudflare-pages');

    await renderManualSetup({organization});

    // Pages keeps its existing onboarding and is left out of the runtime selector
    expect(
      await screen.findByRole('button', {name: 'Vercel AI SDK'})
    ).toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'Node'})).not.toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'Cloudflare'})).not.toBeInTheDocument();
  });

  it('does not offer Cloudflare-only SDKs to Bun projects', async () => {
    const {organization} = setupProject('bun');

    await renderManualSetup({organization});

    await userEvent.click(await screen.findByRole('button', {name: 'Vercel AI SDK'}));
    expect(await screen.findByRole('option', {name: 'Mastra'})).toBeInTheDocument();
    expect(screen.queryByRole('option', {name: 'Workers AI'})).not.toBeInTheDocument();
    expect(
      screen.queryByRole('option', {name: 'Cloudflare Agents SDK'})
    ).not.toBeInTheDocument();
  });

  it('offers every SDK regardless of the selected runtime', async () => {
    const {organization} = setupProject('node');

    await renderManualSetup({organization});

    // On the Node runtime both the Node-only (Mastra) and Cloudflare-only
    // (Workers AI) SDKs are offered; the list is no longer filtered by runtime.
    await userEvent.click(await screen.findByRole('button', {name: 'Vercel AI SDK'}));
    expect(await screen.findByRole('option', {name: 'Workers AI'})).toBeInTheDocument();
    expect(screen.getByRole('option', {name: 'Mastra'})).toBeInTheDocument();
  });

  it('pins and locks the runtime to Cloudflare when a Cloudflare-only SDK is selected', async () => {
    const {organization} = setupProject('node');

    await renderManualSetup({organization});

    // Node runtime is selected by default
    expect(await screen.findByRole('button', {name: 'Node'})).toBeInTheDocument();

    await userEvent.click(await screen.findByRole('button', {name: 'Vercel AI SDK'}));
    await userEvent.click(await screen.findByRole('option', {name: 'Workers AI'}));

    // The runtime flips to Cloudflare, the selector is locked, and the Cloudflare
    // install instructions render.
    const runtimeSelector = await screen.findByRole('button', {name: 'Cloudflare'});
    expect(runtimeSelector).toBeDisabled();
    expect(screen.queryByRole('button', {name: 'Node'})).not.toBeInTheDocument();
    expect(
      (
        await screen.findAllByText(
          textWithMarkupMatcher(/npm install @sentry\/cloudflare/)
        )
      ).length
    ).toBeGreaterThan(0);
  });

  it('keeps the runtime selector interactive for a runtime-agnostic SDK (Flue)', async () => {
    const {organization} = setupProject('node');

    await renderManualSetup({organization});

    await userEvent.click(await screen.findByRole('button', {name: 'Vercel AI SDK'}));
    await userEvent.click(await screen.findByRole('option', {name: 'Flue'}));

    // Flue runs on both runtimes, so the Node selector stays and is not locked.
    const runtimeSelector = await screen.findByRole('button', {name: 'Node'});
    expect(runtimeSelector).toBeEnabled();

    // The user can still switch to Cloudflare.
    await userEvent.click(runtimeSelector);
    expect(await screen.findByRole('option', {name: 'Cloudflare'})).toBeInTheDocument();
  });

  it('pins and locks the runtime to Node when a Node-only SDK is selected', async () => {
    const {organization} = setupProject('node');

    await renderManualSetup({organization});

    // Manually switch to the Cloudflare runtime first
    await userEvent.click(await screen.findByRole('button', {name: 'Node'}));
    await userEvent.click(await screen.findByRole('option', {name: 'Cloudflare'}));
    expect(await screen.findByRole('button', {name: 'Cloudflare'})).toBeInTheDocument();

    // Selecting Mastra (Node-only) flips the runtime back to Node and locks it
    await userEvent.click(await screen.findByRole('button', {name: 'Vercel AI SDK'}));
    await userEvent.click(await screen.findByRole('option', {name: 'Mastra'}));

    const runtimeSelector = await screen.findByRole('button', {name: 'Node'});
    expect(runtimeSelector).toBeDisabled();
    expect(screen.queryByRole('button', {name: 'Cloudflare'})).not.toBeInTheDocument();
  });

  it('hides the runtime selector and shows the Node setup for Pi Durable', async () => {
    const {organization} = setupProject('node');

    await renderManualSetup({
      organization,
      initialRouterConfig: {
        location: {pathname: '/', query: {deploymentTarget: 'cloudflare'}},
      },
    });

    expect(await screen.findByRole('button', {name: 'Cloudflare'})).toBeInTheDocument();

    await userEvent.click(await screen.findByRole('button', {name: 'Vercel AI SDK'}));
    await userEvent.click(await screen.findByRole('option', {name: 'Pi Durable'}));

    // Even with Cloudflare selected before, Pi Durable gets the Node setup and
    // no runtime selector, locked or not.
    expect(
      await screen.findByText(/Install the Sentry Node SDK in your Pi Durable project/)
    ).toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'Node'})).not.toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'Cloudflare'})).not.toBeInTheDocument();
  });

  it('offers the Node, Cloudflare, Deno, and Bun runtimes in Pi Durable projects', async () => {
    const {organization} = setupProject('node-pi-durable');

    await renderManualSetup({organization});

    const runtimeSelector = await screen.findByRole('button', {name: 'Node'});
    expect(runtimeSelector).toBeEnabled();
    expect(screen.queryByRole('button', {name: 'Pi Durable'})).not.toBeInTheDocument();

    await userEvent.click(runtimeSelector);
    expect(
      (await screen.findAllByRole('option')).map(option => option.textContent)
    ).toEqual(['Node', 'Cloudflare', 'Deno', 'Bun']);
  });

  it.each([
    ['Cloudflare', /Install the Sentry Cloudflare SDK in your Worker/],
    ['Deno', /there is nothing to install/],
    ['Bun', /Install the Sentry Bun SDK in your Pi Durable project/],
  ])(
    'switches the Pi Durable project instructions to %s',
    async (runtime, installText) => {
      const {organization} = setupProject('node-pi-durable');

      await renderManualSetup({organization});

      await userEvent.click(await screen.findByRole('button', {name: 'Node'}));
      await userEvent.click(await screen.findByRole('option', {name: runtime}));

      expect(await screen.findByRole('button', {name: runtime})).toBeInTheDocument();
      expect(await screen.findByText(installText)).toBeInTheDocument();
    }
  );

  it('shows the Cloudflare setup for Pi Durable in Cloudflare Workers projects', async () => {
    const {organization} = setupProject('node-cloudflare-workers');

    await renderManualSetup({organization});

    await userEvent.click(await screen.findByRole('button', {name: 'Vercel AI SDK'}));
    await userEvent.click(await screen.findByRole('option', {name: 'Pi Durable'}));

    expect(
      await screen.findByText(/Install the Sentry Cloudflare SDK in your Worker/)
    ).toBeInTheDocument();
    expect(
      (
        await screen.findAllByText(
          textWithMarkupMatcher(/npm install @sentry\/cloudflare/)
        )
      ).length
    ).toBeGreaterThan(0);
  });

  it('switches instructions when the deployment target changes', async () => {
    const {organization} = setupProject('node');

    await renderManualSetup({organization});

    // Starts on the Node target
    expect(
      (await screen.findAllByText(textWithMarkupMatcher(/npm install @sentry\/node/)))
        .length
    ).toBeGreaterThan(0);

    await userEvent.click(screen.getByRole('button', {name: 'Node'}));
    await userEvent.click(await screen.findByRole('option', {name: 'Cloudflare'}));

    expect(
      (
        await screen.findAllByText(
          textWithMarkupMatcher(/npm install @sentry\/cloudflare/)
        )
      ).length
    ).toBeGreaterThan(0);
  });
});

describe('AgentTracingEmptyState', () => {
  it('shows agent setup for the onboarding project by default', async () => {
    const organization = OrganizationFixture();
    const project = ProjectFixture({platform: 'python', firstTransactionEvent: false});

    ProjectsStore.loadInitialData([project]);
    PageFiltersStore.onInitializeUrlState(
      PageFiltersFixture({projects: [Number(project.id)]}),
      false
    );
    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/keys/`,
      body: ProjectKeysFixture(),
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/`,
      body: {data: []},
    });

    render(<AgentTracingEmptyState surface="overview" />, {organization});

    expect(
      await screen.findByText('See What Your AI Agents Are Doing')
    ).toBeInTheDocument();
    expect(screen.getByRole('radio', {name: 'Using my coding agent'})).toBeChecked();
    expect(screen.getByText(/to set up AI agent tracing/)).toBeInTheDocument();
    expect(
      screen.getByText("Waiting for this project's first agent events")
    ).toBeInTheDocument();
  });

  it.each([
    {surface: 'overview', title: 'See What Your AI Agents Are Doing'},
    {surface: 'models', title: 'Compare the Models Behind Your Agents'},
    {surface: 'tools', title: 'See How Your Agents Use Tools'},
  ] as const)('shows the $surface header', async ({surface, title}) => {
    const {organization} = setupProject('node');

    render(<AgentTracingEmptyState surface={surface} />, {organization});

    expect(await screen.findByRole('heading', {name: title})).toBeInTheDocument();
    expect(screen.getByText('Set up Agent Tracing for')).toBeInTheDocument();
  });
});

describe('AgentTracingEmptyState in Conversations', () => {
  afterEach(() => {
    MockApiClient.clearMockResponses();
  });

  async function renderConversationsManualSetup(platform: PlatformKey) {
    const {organization} = setupProject(platform);
    render(<AgentTracingEmptyState surface="conversations" onDismiss={jest.fn()} />, {
      organization,
    });
    await userEvent.click(await screen.findByRole('radio', {name: 'Manually'}));
  }

  function expectUserStepImport(specifier: string) {
    const userStepImport = new RegExp(
      `import \\* as Sentry from "${specifier}";\\s*// Call this once per request`
    );
    expect(
      screen.getAllByText(textWithMarkupMatcher(userStepImport)).length
    ).toBeGreaterThan(0);
  }

  it('shows agent setup for the onboarding project by default', async () => {
    const {organization} = setupProject('node');

    render(<AgentTracingEmptyState surface="conversations" onDismiss={jest.fn()} />, {
      organization,
    });

    expect(
      await screen.findByText('See Exactly What Your Agent Said')
    ).toBeInTheDocument();
    expect(screen.getByRole('radio', {name: 'Using my coding agent'})).toBeChecked();
    expect(screen.getByText(/to set up AI agent tracing/)).toBeInTheDocument();
    expect(
      screen.getByText("Waiting for this project's first conversation")
    ).toBeInTheDocument();
  });

  it('lets users dismiss onboarding once the first conversation arrives', async () => {
    const {organization} = setupProject('node');
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/`,
      body: {data: [{id: '1'}]},
    });
    const onDismiss = jest.fn();

    render(<AgentTracingEmptyState surface="conversations" onDismiss={onDismiss} />, {
      organization,
    });

    await userEvent.click(
      await screen.findByRole('button', {name: 'View Conversations'})
    );
    expect(onDismiss).toHaveBeenCalled();
  });

  it('adds the conversation ID and user steps to the platform steps', async () => {
    await renderConversationsManualSetup('node');

    expect(await screen.findByText('Set Conversation ID')).toBeInTheDocument();
    expect(screen.getByText('Identify Users (optional)')).toBeInTheDocument();
    expect(screen.queryByRole('link', {name: 'Conversations'})).not.toBeInTheDocument();
  });

  it.each(['Eve', 'Flue', 'Pi Durable'])(
    'hides only the conversation ID step for %s, keeping the user step',
    async integration => {
      await renderConversationsManualSetup('node');

      expect(await screen.findByText('Set Conversation ID')).toBeInTheDocument();

      await userEvent.click(screen.getByRole('button', {name: 'Vercel AI SDK'}));
      await userEvent.click(await screen.findByRole('option', {name: integration}));

      expect(screen.queryByText('Set Conversation ID')).not.toBeInTheDocument();
      expect(screen.getByText('Identify Users (optional)')).toBeInTheDocument();
    }
  );

  it('imports the selected Pi Durable runtime SDK in the user step', async () => {
    await renderConversationsManualSetup('node-pi-durable');

    await userEvent.click(await screen.findByRole('button', {name: 'Node'}));
    await userEvent.click(await screen.findByRole('option', {name: 'Bun'}));

    expect(
      await screen.findByText(/Install the Sentry Bun SDK in your Pi Durable project/)
    ).toBeInTheDocument();
    expectUserStepImport('@sentry/bun');
  });

  it.each([
    {platform: 'deno', specifier: 'npm:@sentry/deno'},
    {platform: 'bun', specifier: '@sentry/bun'},
    {platform: 'javascript-nextjs', specifier: '@sentry/nextjs'},
    {platform: 'node-cloudflare-pages', specifier: '@sentry/cloudflare'},
  ] as const)(
    'imports the SDK of a $platform project in the user step',
    async ({platform, specifier}) => {
      await renderConversationsManualSetup(platform);

      expect(await screen.findByText('Identify Users (optional)')).toBeInTheDocument();
      expectUserStepImport(specifier);
    }
  );

  it('imports the SDK the Mastra setup installs in a Bun project', async () => {
    await renderConversationsManualSetup('bun');

    await userEvent.click(await screen.findByRole('button', {name: 'Vercel AI SDK'}));
    await userEvent.click(await screen.findByRole('option', {name: 'Mastra'}));

    expect(await screen.findByText('Identify Users (optional)')).toBeInTheDocument();
    expectUserStepImport('@sentry/node');
  });
});
