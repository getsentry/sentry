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

afterEach(() => {
  MockApiClient.clearMockResponses();
});

describe('AgentTracingEmptyState on the AI Agents dashboards', () => {
  async function renderManualSetup(options: Parameters<typeof render>[1]) {
    render(<AgentTracingEmptyState surface="overview" />, options);
    await userEvent.click(await screen.findByRole('radio', {name: 'Manually'}));
  }

  it('shows placeholder text for an unsupported platform without docs', async () => {
    const {organization} = setupProject('javascript');

    render(<AgentTracingEmptyState surface="overview" />, {organization});

    expect(
      await screen.findByText(
        /Agent tracing isn't available for Browser JavaScript projects yet/
      )
    ).toBeInTheDocument();
    expect(screen.queryByRole('radio', {name: 'Manually'})).not.toBeInTheDocument();
    expect(
      screen.queryByText("Waiting for this project's first agent events")
    ).not.toBeInTheDocument();
  });

  it('links the docs for an unsupported platform that has them', async () => {
    const {organization} = setupProject('ruby-rails');

    render(<AgentTracingEmptyState surface="overview" />, {organization});

    expect(
      await screen.findByRole('link', {name: 'Instrument Agents for Ruby'})
    ).toHaveAttribute(
      'href',
      'https://docs.sentry.io/platforms/ruby/tracing/instrumentation/custom-instrumentation/ai-agents-module/'
    );
    expect(screen.queryByRole('radio', {name: 'Manually'})).not.toBeInTheDocument();
    expect(
      screen.getByText("Waiting for this project's first agent events")
    ).toBeInTheDocument();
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

  it.each([
    {platform: 'node', showsNote: true},
    {platform: 'node-mastra', showsNote: false},
  ] as const)(
    'shows the Conversations note for a $platform project: $showsNote',
    async ({platform, showsNote}) => {
      const {organization} = setupProject(platform);

      await renderManualSetup({organization});

      expect(await screen.findByText('Install Sentry')).toBeInTheDocument();
      expect(!!screen.queryByRole('link', {name: 'Conversations'})).toBe(showsNote);
    }
  );

  it('switches instructions when the deployment target changes', async () => {
    const {organization} = setupProject('node');

    await renderManualSetup({organization});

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

  it('shows agent setup for the onboarding project by default', async () => {
    const {organization} = setupProject('python');

    render(<AgentTracingEmptyState surface="overview" />, {organization});

    expect(
      await screen.findByRole('radio', {name: 'Using my coding agent'})
    ).toBeChecked();
    expect(screen.getByText(/to set up AI agent tracing/)).toBeInTheDocument();
    expect(
      screen.getByText("Waiting for this project's first agent events")
    ).toBeInTheDocument();
  });
});

describe('AgentTracingEmptyState in Conversations', () => {
  async function renderConversationsManualSetup(platform: PlatformKey) {
    const {organization} = setupProject(platform);
    render(<AgentTracingEmptyState surface="conversations" onDismiss={jest.fn()} />, {
      organization,
    });
    await userEvent.click(await screen.findByRole('radio', {name: 'Manually'}));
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

  it("imports the project's own SDK in the user step", async () => {
    await renderConversationsManualSetup('deno');

    expect(await screen.findByText('Identify Users (optional)')).toBeInTheDocument();
    expect(
      screen.getAllByText(
        textWithMarkupMatcher(
          /import \* as Sentry from "npm:@sentry\/deno";\s*\/\/ Call this once per request/
        )
      ).length
    ).toBeGreaterThan(0);
  });
});
