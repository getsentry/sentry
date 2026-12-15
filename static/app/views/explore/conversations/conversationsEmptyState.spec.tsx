import {OrganizationFixture} from 'sentry-fixture/organization';
import {PageFiltersFixture} from 'sentry-fixture/pageFilters';
import {ProjectFixture} from 'sentry-fixture/project';
import {ProjectKeysFixture} from 'sentry-fixture/projectKeys';

import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';
import {textWithMarkupMatcher} from 'sentry-test/utils';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import type {PlatformKey} from 'sentry/types/platform';

import {ConversationsEmptyState} from './conversationsEmptyState';

describe('ConversationsEmptyState', () => {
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
    // The footer waits for the first conversation span.
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/`,
      body: {data: []},
    });

    return {organization, project};
  }

  afterEach(() => {
    MockApiClient.clearMockResponses();
  });

  async function renderManualSetup(platform: PlatformKey) {
    const {organization} = setupProject(platform);
    render(<ConversationsEmptyState onDismiss={jest.fn()} />, {organization});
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

    render(<ConversationsEmptyState onDismiss={jest.fn()} />, {organization});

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

    render(<ConversationsEmptyState onDismiss={onDismiss} />, {organization});

    await userEvent.click(
      await screen.findByRole('button', {name: 'View Conversations'})
    );
    expect(onDismiss).toHaveBeenCalled();
  });

  it('adds the conversation ID and user steps to the platform steps', async () => {
    await renderManualSetup('node');

    expect(await screen.findByText('Set Conversation ID')).toBeInTheDocument();
    expect(screen.getByText('Identify Users (optional)')).toBeInTheDocument();
    expect(screen.queryByRole('link', {name: 'Conversations'})).not.toBeInTheDocument();
  });

  it('shows only a docs link, with no agent prompt, for an unsupported platform', async () => {
    const {organization} = setupProject('javascript');

    render(<ConversationsEmptyState onDismiss={jest.fn()} />, {organization});

    expect(
      await screen.findByRole('button', {name: 'Go to Documentation'})
    ).toHaveAttribute(
      'href',
      'https://docs.sentry.io/platforms/javascript/guides/node/agent-tracing/manual-instrumentation/'
    );
    expect(
      screen.queryByRole('radio', {name: 'Using my coding agent'})
    ).not.toBeInTheDocument();
    expect(
      screen.queryByText("Waiting for this project's first conversation")
    ).not.toBeInTheDocument();
  });

  it.each(['Eve', 'Flue', 'Pi Durable'])(
    'hides only the conversation ID step for %s, keeping the user step',
    async integration => {
      await renderManualSetup('node');

      expect(await screen.findByText('Set Conversation ID')).toBeInTheDocument();

      await userEvent.click(screen.getByRole('button', {name: 'Vercel AI SDK'}));
      await userEvent.click(await screen.findByRole('option', {name: integration}));

      expect(screen.queryByText('Set Conversation ID')).not.toBeInTheDocument();
      expect(screen.getByText('Identify Users (optional)')).toBeInTheDocument();
    }
  );

  it('imports the selected Pi Durable runtime SDK in the user step', async () => {
    await renderManualSetup('node-pi-durable');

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
      await renderManualSetup(platform);

      expect(await screen.findByText('Identify Users (optional)')).toBeInTheDocument();
      expectUserStepImport(specifier);
    }
  );

  it('imports the SDK the Mastra setup installs in a Bun project', async () => {
    await renderManualSetup('bun');

    await userEvent.click(await screen.findByRole('button', {name: 'Vercel AI SDK'}));
    await userEvent.click(await screen.findByRole('option', {name: 'Mastra'}));

    expect(await screen.findByText('Identify Users (optional)')).toBeInTheDocument();
    expectUserStepImport('@sentry/node');
  });
});
