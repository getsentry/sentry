import {OrganizationFixture} from 'sentry-fixture/organization';
import {PageFiltersFixture} from 'sentry-fixture/pageFilters';
import {ProjectFixture} from 'sentry-fixture/project';
import {ProjectKeysFixture} from 'sentry-fixture/projectKeys';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';
import {textWithMarkupMatcher} from 'sentry-test/utils';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import type {PlatformKey} from 'sentry/types/platform';

import {
  AI_AGENTS_GETTING_STARTED_DOCS_LINK,
  AI_CONVERSATIONS_DOCS_LINK,
} from './utils/docsLinks';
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

describe('AgentTracingEmptyState', () => {
  it.each([
    {surface: 'overview', platform: 'python', title: 'See What Your AI Agents Are Doing'},
    {
      surface: 'conversations',
      platform: 'node',
      title: 'See Exactly What Your Agent Said',
    },
    // The agent works out the platform from the code.
    {surface: 'overview', platform: 'other', title: 'See What Your AI Agents Are Doing'},
  ] as const)(
    'shows the agent prompt on $surface for a $platform project',
    async ({surface, platform, title}) => {
      const {organization} = setupProject(platform);

      render(<AgentTracingEmptyState surface={surface} onReceived={jest.fn()} />, {
        organization,
      });

      expect(await screen.findByRole('heading', {name: title})).toBeInTheDocument();
      expect(screen.getByRole('radio', {name: 'Using my coding agent'})).toBeChecked();
      expect(screen.getByText(/to set up AI agent tracing/)).toBeInTheDocument();
      expect(
        screen.getByText("Waiting for this project's first agent events")
      ).toBeInTheDocument();
    }
  );

  it('shows placeholder text for an unsupported platform without docs', async () => {
    const {organization} = setupProject('javascript');

    render(<AgentTracingEmptyState surface="overview" onReceived={jest.fn()} />, {
      organization,
    });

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

    render(<AgentTracingEmptyState surface="overview" onReceived={jest.fn()} />, {
      organization,
    });

    expect(
      await screen.findByRole('link', {name: 'Instrument Agents for Ruby'})
    ).toBeInTheDocument();
    expect(screen.queryByRole('radio', {name: 'Manually'})).not.toBeInTheDocument();
    expect(
      screen.getByText("Waiting for this project's first agent events")
    ).toBeInTheDocument();
  });

  it('has no manual steps or docs link for a project with no known platform', async () => {
    const {organization} = setupProject('other');

    render(<AgentTracingEmptyState surface="overview" onReceived={jest.fn()} />, {
      organization,
    });
    await userEvent.click(await screen.findByRole('radio', {name: 'Manually'}));

    expect(
      screen.getByText(/The manual setup steps depend on the project's platform/)
    ).toBeInTheDocument();
    expect(
      screen.queryByRole('button', {name: 'Go to Documentation'})
    ).not.toBeInTheDocument();
  });

  it('links to the docs when the project has no DSN', async () => {
    const {organization, project} = setupProject('node');
    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/keys/`,
      body: [],
    });

    render(<AgentTracingEmptyState surface="overview" onReceived={jest.fn()} />, {
      organization,
    });
    await userEvent.click(await screen.findByRole('radio', {name: 'Manually'}));

    expect(
      await screen.findByText(/The agent tracing setup steps aren't available/)
    ).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Go to Documentation'})).toHaveAttribute(
      'href',
      AI_AGENTS_GETTING_STARTED_DOCS_LINK
    );
  });

  it('shows the data once the first agent events arrive', async () => {
    const {organization} = setupProject('node');
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/`,
      body: {data: [{id: '1'}]},
    });
    const onReceived = jest.fn();

    render(<AgentTracingEmptyState surface="overview" onReceived={onReceived} />, {
      organization,
    });

    expect(
      await screen.findByText(/We've received this project's first agent events!/)
    ).toBeInTheDocument();
    expect(onReceived).toHaveBeenCalledTimes(1);
  });

  it('notes how to turn on Conversations in the manual steps', async () => {
    const {organization} = setupProject('node');

    render(<AgentTracingEmptyState surface="overview" onReceived={jest.fn()} />, {
      organization,
    });
    await userEvent.click(await screen.findByRole('radio', {name: 'Manually'}));

    expect(await screen.findByText('Install Sentry')).toBeInTheDocument();
    expect(screen.getByRole('link', {name: 'Conversations'})).toHaveAttribute(
      'href',
      AI_CONVERSATIONS_DOCS_LINK
    );
  });

  it('leaves out the Conversations note for frameworks that set the ID', async () => {
    const {organization} = setupProject('node-mastra');

    render(<AgentTracingEmptyState surface="overview" onReceived={jest.fn()} />, {
      organization,
    });
    await userEvent.click(await screen.findByRole('radio', {name: 'Manually'}));

    expect(await screen.findByText('Install Sentry')).toBeInTheDocument();
    expect(screen.queryByRole('link', {name: 'Conversations'})).not.toBeInTheDocument();
  });

  it('switches instructions when the deployment target changes', async () => {
    const {organization} = setupProject('node');

    render(<AgentTracingEmptyState surface="overview" onReceived={jest.fn()} />, {
      organization,
    });
    await userEvent.click(await screen.findByRole('radio', {name: 'Manually'}));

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

describe('AgentTracingEmptyState for a project without conversations', () => {
  it('only asks for a conversation ID and the user', async () => {
    const {organization} = setupProject('node');

    render(
      <AgentTracingEmptyState
        surface="conversations"
        setup="conversation"
        onReceived={jest.fn()}
      />,
      {organization}
    );

    expect(await screen.findByText('Set Conversation ID')).toBeInTheDocument();
    expect(screen.getByText('Identify Users (optional)')).toBeInTheDocument();
    expect(screen.queryByText('Install Sentry')).not.toBeInTheDocument();
    expect(screen.queryByRole('radio', {name: 'Manually'})).not.toBeInTheDocument();
    expect(
      screen.getByText("Waiting for this project's first conversation")
    ).toBeInTheDocument();
  });

  it('skips the conversation ID step for integrations that set it', async () => {
    const {organization} = setupProject('node');

    render(
      <AgentTracingEmptyState
        surface="conversations"
        setup="conversation"
        onReceived={jest.fn()}
      />,
      {organization}
    );
    expect(await screen.findByText('Set Conversation ID')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Vercel AI SDK'}));
    await userEvent.click(await screen.findByRole('option', {name: 'Eve'}));

    expect(screen.queryByText('Set Conversation ID')).not.toBeInTheDocument();
    expect(screen.getByText('Identify Users (optional)')).toBeInTheDocument();
  });

  it("imports the project's own SDK in the user step", async () => {
    const {organization} = setupProject('deno');

    render(
      <AgentTracingEmptyState
        surface="conversations"
        setup="conversation"
        onReceived={jest.fn()}
      />,
      {organization}
    );

    expect(await screen.findByText('Identify Users (optional)')).toBeInTheDocument();
    expect(
      screen.getAllByText(
        textWithMarkupMatcher(
          /import \* as Sentry from "npm:@sentry\/deno";\s*\/\/ Call this once per request/
        )
      ).length
    ).toBeGreaterThan(0);
  });

  it('links the Conversations docs for platforms without setup steps', async () => {
    const {organization} = setupProject('go');

    render(
      <AgentTracingEmptyState
        surface="conversations"
        setup="conversation"
        onReceived={jest.fn()}
      />,
      {organization}
    );

    expect(
      await screen.findByRole('link', {name: 'Read the Conversations docs'})
    ).toHaveAttribute('href', AI_CONVERSATIONS_DOCS_LINK);
    expect(screen.queryByText(/isn't available/)).not.toBeInTheDocument();
    expect(
      screen.getByText("Waiting for this project's first conversation")
    ).toBeInTheDocument();
  });

  it('shows the conversations once the first one arrives', async () => {
    const {organization} = setupProject('node');
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/`,
      body: {data: [{id: '1'}]},
    });
    const onReceived = jest.fn();

    render(
      <AgentTracingEmptyState
        surface="conversations"
        setup="conversation"
        onReceived={onReceived}
      />,
      {organization}
    );

    await waitFor(() => expect(onReceived).toHaveBeenCalledTimes(1));
    expect(
      screen.getByText(/We've received this project's first conversation!/)
    ).toBeInTheDocument();
  });
});
