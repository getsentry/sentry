import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';
import {ProjectKeysFixture} from 'sentry-fixture/projectKeys';
import {RouterFixture} from 'sentry-fixture/routerFixture';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';
import {textWithMarkupMatcher} from 'sentry-test/utils';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {withPerformanceOnboarding} from 'sentry/data/platformCategories';
import {trackAnalytics} from 'sentry/utils/analytics';
import {testableWindowLocation} from 'sentry/utils/testableWindowLocation';
import {Tab} from 'sentry/views/explore/hooks/useTab';

import {LegacyOnboarding, Onboarding} from './onboarding';

jest.mock('sentry/utils/analytics');

function countTracked(eventKey: string) {
  return jest.mocked(trackAnalytics).mock.calls.filter(([key]) => key === eventKey)
    .length;
}

describe('Performance Onboarding View > Unsupported Banner', () => {
  beforeEach(() => {
    PageFiltersStore.reset();
  });

  const organization = OrganizationFixture();

  it('Displays unsupported banner for unsupported projects', () => {
    const project = ProjectFixture({platform: 'nintendo-switch'});
    render(<LegacyOnboarding organization={organization} project={project} />);

    expect(screen.getByTestId('unsupported-alert')).toBeInTheDocument();
  });

  it('Does not display unsupported banner for supported projects', () => {
    const project = ProjectFixture({platform: 'java'});
    render(<LegacyOnboarding organization={organization} project={project} />);

    expect(screen.queryByTestId('unsupported-alert')).not.toBeInTheDocument();
  });
});

describe('Testing new onboarding ui', () => {
  const organization = OrganizationFixture();

  beforeEach(() => {
    jest.clearAllMocks();
    MockApiClient.addMockResponse({
      url: '/projects/org-slug/project-slug/keys/',
      method: 'GET',
      body: [ProjectKeysFixture()[0]],
    });

    MockApiClient.addMockResponse({url: '/organizations/org-slug/sdks/', method: 'GET'});

    PageFiltersStore.init();
  });

  it('Renders updated ui', async () => {
    const projectMock = ProjectFixture({
      platform: 'javascript-react',
      access: ['project:read', 'event:write'],
    });

    MockApiClient.addMockResponse({
      url: '/projects/org-slug/project-slug/',
      method: 'GET',
      body: projectMock,
    });

    render(<Onboarding organization={organization} project={projectMock} />);
    expect(await screen.findByText('Tracing in Sentry')).toBeInTheDocument();
    expect(await screen.findByText('AI-Assisted Setup')).toBeInTheDocument();
    expect(
      screen.getByText(
        textWithMarkupMatcher('First, run this command to install the Sentry plugin:')
      )
    ).toBeInTheDocument();
    expect(screen.getByRole('link', {name: 'Sentry plugin'})).toHaveAttribute(
      'href',
      'https://docs.sentry.io/ai/agent-plugin/'
    );
    expect(
      screen.getByText('Then paste this in your agent of choice:')
    ).toBeInTheDocument();

    expect(
      await screen.findByText(
        textWithMarkupMatcher(
          'Add the Sentry SDK as a dependency using npm, yarn, or pnpm'
        )
      )
    ).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Next'}));

    expect(
      await screen.findByText(
        textWithMarkupMatcher(
          "Configuration should happen as early as possible in your application's lifecycle."
        )
      )
    ).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Next'}));

    expect(await screen.findByText(/Add Distributed Tracing/)).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Next'}));

    expect(
      await screen.findByText(/Verify that performance monitoring is working correctly/)
    ).toBeInTheDocument();

    expect(
      await screen.findByText("Waiting for this project's first trace")
    ).toBeInTheDocument();
  });

  it('tracks the AI setup snippets as copied for traces', async () => {
    const projectMock = ProjectFixture({
      platform: 'javascript-react',
      access: ['project:read', 'event:write'],
    });

    MockApiClient.addMockResponse({
      url: '/projects/org-slug/project-slug/',
      method: 'GET',
      body: projectMock,
    });

    Object.assign(navigator, {
      clipboard: {writeText: jest.fn().mockResolvedValue(undefined)},
    });

    render(<Onboarding organization={organization} project={projectMock} />);
    expect(await screen.findByText('AI-Assisted Setup')).toBeInTheDocument();

    // The AI-assisted column leads the panel, so its install command and prompt
    // are the first two snippets in the DOM.
    const [installCommand, prompt] = screen.getAllByRole('button', {
      name: 'Copy snippet',
    });

    await userEvent.click(installCommand!);
    expect(trackAnalytics).toHaveBeenCalledWith('onboarding.ai_prompt_copied', {
      organization,
      platform: 'javascript-react',
      product: 'traces',
      project_id: projectMock.id,
      source: 'install_command',
    });
    expect(countTracked('onboarding.ai_prompt_copied')).toBe(1);

    await userEvent.click(prompt!);
    expect(trackAnalytics).toHaveBeenCalledWith('onboarding.ai_prompt_copied', {
      organization,
      platform: 'javascript-react',
      product: 'traces',
      project_id: projectMock.id,
      source: 'prompt',
    });
    expect(countTracked('onboarding.ai_prompt_copied')).toBe(2);
  });

  it('tracks the view once, with the project and the legacy variant', async () => {
    const projectMock = ProjectFixture({platform: 'javascript-react'});

    MockApiClient.addMockResponse({
      url: '/projects/org-slug/project-slug/',
      method: 'GET',
      body: projectMock,
    });

    const {rerender} = render(
      <Onboarding organization={organization} project={projectMock} />
    );

    await waitFor(() =>
      expect(trackAnalytics).toHaveBeenCalledWith('trace.tracing_onboarding', {
        organization,
        platform: 'javascript-react',
        project_id: projectMock.id,
        supports_onboarding_checklist: true,
        supports_performance: true,
        variant: 'legacy',
      })
    );
    expect(await screen.findByText('AI-Assisted Setup')).toBeInTheDocument();

    // Polling for the first trace replaces the project object, and store updates
    // replace the organization object. Neither is a second view.
    rerender(<Onboarding organization={{...organization}} project={{...projectMock}} />);

    expect(await screen.findByText('AI-Assisted Setup')).toBeInTheDocument();
    expect(countTracked('trace.tracing_onboarding')).toBe(1);
  });

  it('links to Trace Explorer docs when the tracing checklist is unavailable', async () => {
    const platform = 'react-native';
    expect(withPerformanceOnboarding.has(platform)).toBe(false);

    const projectMock = ProjectFixture({platform});

    MockApiClient.addMockResponse({
      url: '/projects/org-slug/project-slug/',
      method: 'GET',
      body: projectMock,
    });

    render(<Onboarding organization={organization} project={projectMock} />);

    expect(
      await screen.findByRole('button', {name: 'Go to Documentation'})
    ).toHaveAttribute('href', 'https://docs.sentry.io/product/trace-explorer/');
  });

  it('when the first trace is received, display a busy button "Take me to my trace"', async () => {
    const projectMock = ProjectFixture({
      platform: 'javascript-react',
      firstTransactionEvent: true,
    });

    MockApiClient.addMockResponse({
      url: '/projects/org-slug/project-slug/',
      method: 'GET',
      body: projectMock,
    });

    PageFiltersStore.onInitializeUrlState({
      projects: [parseInt(projectMock.id, 10)],
      environments: [],
      datetime: {period: '14d', start: null, end: null, utc: null},
    });

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/traces/`,
      body: {data: [], meta: {}},
      match: [
        MockApiClient.matchQuery({
          project: [parseInt(projectMock.id, 10)],
          environment: [],
          statsPeriod: '14d',
          dataset: 'spans',
          query: undefined,
          sort: 'timestamp',
          per_page: 1,
          cursor: undefined,
          breakdownSlices: 40,
        }),
      ],
    });

    render(<Onboarding organization={organization} project={projectMock} />, {
      initialRouterConfig: {
        location: {pathname: RouterFixture().location.pathname, query: {guidedStep: '4'}},
      },
    });

    expect(
      await screen.findByRole('button', {name: 'Take me to my trace'})
    ).toHaveAttribute('aria-busy', 'true');
  });

  it('when the first trace is processed, display an enabled button "Take me to my trace"', async () => {
    const projectMock = ProjectFixture({
      platform: 'javascript-react',
      firstTransactionEvent: true,
    });

    MockApiClient.addMockResponse({
      url: '/projects/org-slug/project-slug/',
      method: 'GET',
      body: projectMock,
    });

    PageFiltersStore.onInitializeUrlState({
      projects: [parseInt(projectMock.id, 10)],
      environments: [],
      datetime: {period: '14d', start: null, end: null, utc: null},
    });

    const trace = {
      breakdowns: [],
      duration: 333,
      rootDuration: 333,
      end: 456,
      matchingSpans: 1,
      name: 'name',
      numErrors: 1,
      numOccurrences: 1,
      numSpans: 2,
      project: 'project',
      slices: 10,
      start: 123,
      trace: '00000000000000000000000000000000',
    };

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/traces/`,
      body: {data: [trace], meta: {}},
      match: [
        MockApiClient.matchQuery({
          project: [parseInt(projectMock.id, 10)],
          environment: [],
          statsPeriod: '14d',
          dataset: 'spans',
          query: undefined,
          sort: 'timestamp',
          per_page: 1,
          cursor: undefined,
          breakdownSlices: 40,
        }),
      ],
    });

    const traceHref = `/?query=trace%3A${trace.trace}&table=${Tab.TRACE}`;

    render(<Onboarding organization={organization} project={projectMock} />, {
      initialRouterConfig: {
        location: {pathname: '/onboarding/', query: {guidedStep: '4'}},
      },
    });

    const traceButton = await screen.findByRole('button', {name: 'Take me to my trace'});
    await waitFor(() => expect(traceButton).toHaveAttribute('aria-busy', 'false'));

    expect(testableWindowLocation.assign).not.toHaveBeenCalled();

    await userEvent.click(
      await screen.findByRole('button', {name: 'Take me to my trace'})
    );

    expect(testableWindowLocation.assign).toHaveBeenCalledWith(traceHref);
  });
});
