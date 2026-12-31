import {Outlet} from 'react-router';
import {MetricDetectorFixture} from 'sentry-fixture/detectors';
import {MemberFixture} from 'sentry-fixture/member';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';
import {SeerWorkflowConfigFixture} from 'sentry-fixture/seerWorkflowConfig';
import {UserFixture} from 'sentry-fixture/user';

import {
  render,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

import {ProjectsStore} from 'sentry/stores/projectsStore';
import AutomationsList from 'sentry/views/seerWorkflows/automations';
import type {SeerWorkflowConfigResponse} from 'sentry/views/seerWorkflows/types';

import AutomationRuns from './detail/runs';
import AutomationDetail from './detail';

function getCard(title: string) {
  return within(screen.getByRole('heading', {name: title}).closest('li')!);
}

describe('AutomationsList', () => {
  const organization = OrganizationFixture({features: ['seer-automations']});
  const configsUrl = `/organizations/${organization.slug}/seer/workflows/configs/`;

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/projects/`,
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/members/`,
      body: [],
    });
    ProjectsStore.loadInitialData([
      ProjectFixture({id: '1', slug: 'frontend'}),
      ProjectFixture({id: '2', slug: 'backend'}),
    ]);
  });

  function mockConfigs(configs: SeerWorkflowConfigResponse[]) {
    return MockApiClient.addMockResponse({url: configsUrl, body: {configs}});
  }

  it('renders not found without seer-automations', async () => {
    const request = mockConfigs([SeerWorkflowConfigFixture({id: '1'})]);

    render(<AutomationsList />, {organization: OrganizationFixture()});

    expect(await screen.findByText('404 — Page not found.')).toBeInTheDocument();
    expect(request).not.toHaveBeenCalled();
  });

  it('renders a card for each automation returned by the API', async () => {
    mockConfigs([
      SeerWorkflowConfigFixture({id: '1', strategy: 'agentic_triage'}),
      SeerWorkflowConfigFixture({id: '2', strategy: 'custom_strategy'}),
    ]);

    render(<AutomationsList />, {organization});

    expect(
      await screen.findByRole('heading', {name: 'custom_strategy'})
    ).toBeInTheDocument();
    expect(screen.getAllByRole('listitem')).toHaveLength(2);
    expect(screen.getByRole('heading', {name: 'Agentic Triage'})).toBeInTheDocument();
    expect(
      screen.getByText('Automatically triage and fix the most fixable Issues.')
    ).toBeInTheDocument();
    expect(getCard('custom_strategy').getByText('No description')).toBeInTheDocument();
  });

  it('opens the selected automation and loads its run history', async () => {
    mockConfigs([
      SeerWorkflowConfigFixture({id: '42', strategy: 'breached_metric_investigation'}),
    ]);
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/seer/workflows/runs/`,
      match: [MockApiClient.matchQuery({config: '42', per_page: 20})],
      body: {
        runs: [
          {
            id: '17',
            configId: '42',
            configName: null,
            strategy: 'breached_metric_investigation',
            dateAdded: '2025-04-20T00:00:00Z',
            dateUpdated: '2025-04-20T00:01:00Z',
            dateCompleted: '2025-04-20T00:01:00Z',
            executions: [],
            status: 'complete',
            trigger: null,
          },
        ],
      },
    });
    const {router} = render(<Outlet />, {
      organization,
      initialRouterConfig: {
        location: {pathname: '/organizations/org-slug/seer/automations/'},
        route: '/organizations/:orgId/seer/automations/',
        children: [
          {index: true, element: <AutomationsList />},
          {
            path: ':automationId/',
            element: <AutomationDetail />,
            children: [{path: 'runs/', element: <AutomationRuns />}],
          },
        ],
      },
    });

    await userEvent.click(await screen.findByRole('link', {name: /Breached Metrics/}));
    await userEvent.click(await screen.findByRole('tab', {name: 'Runs'}));

    expect(router.location.pathname).toBe(
      '/organizations/org-slug/seer/automations/42/runs/'
    );
    expect(await screen.findByRole('img', {name: 'Succeeded'})).toBeInTheDocument();
  });

  it('sends the chosen filters to the API', async () => {
    const request = mockConfigs([
      SeerWorkflowConfigFixture({id: '1', name: 'Checkout digest', createdBy: '1'}),
    ]);
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/users/1/`,
      body: UserFixture({id: '1'}),
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/members/`,
      body: [MemberFixture({user: UserFixture({id: '1'})})],
    });

    render(<AutomationsList />, {organization});

    await userEvent.type(
      await screen.findByRole('searchbox', {name: 'Search automations'}),
      'checkout'
    );
    await userEvent.click(screen.getByRole('button', {name: 'Created by Anyone'}));
    await userEvent.click(await screen.findByRole('option', {name: 'Foo Bar'}));
    await userEvent.keyboard('{Escape}');
    await userEvent.click(screen.getByRole('button', {name: 'Type All'}));
    await userEvent.click(screen.getByRole('option', {name: 'Breached Metrics'}));
    await userEvent.keyboard('{Escape}');
    await userEvent.click(screen.getByRole('button', {name: 'Last run Any time'}));
    await userEvent.click(screen.getByRole('option', {name: 'Past 7 days'}));

    await waitFor(() =>
      expect(request).toHaveBeenCalledWith(
        configsUrl,
        expect.objectContaining({
          query: expect.objectContaining({
            query: 'checkout',
            createdBy: ['1'],
            strategy: ['breached_metric_investigation'],
            lastRun: '7d',
          }),
        })
      )
    );
  });

  it('shows an empty state when there are no automations', async () => {
    mockConfigs([]);

    render(<AutomationsList />, {organization});

    expect(await screen.findByText('No automations found.')).toBeInTheDocument();
    expect(screen.queryByRole('listitem')).not.toBeInTheDocument();
  });

  it('shows a retry when configs fail to load', async () => {
    MockApiClient.addMockResponse({url: configsUrl, statusCode: 500});

    render(<AutomationsList />, {organization});

    expect(await screen.findByRole('button', {name: 'Retry'})).toBeInTheDocument();
    expect(screen.queryByRole('listitem')).not.toBeInTheDocument();
  });

  it('shows which projects each config covers', async () => {
    mockConfigs([
      SeerWorkflowConfigFixture({id: '1', strategy: 'all_strategy', projects: [-1]}),
      SeerWorkflowConfigFixture({id: '2', strategy: 'none_strategy', projects: []}),
      SeerWorkflowConfigFixture({
        id: '3',
        strategy: 'some_strategy',
        projects: [2, 99, 1],
      }),
    ]);

    render(<AutomationsList />, {organization});

    await screen.findByRole('heading', {name: 'some_strategy'});
    expect(getCard('all_strategy').getByText('All projects')).toBeInTheDocument();
    expect(getCard('none_strategy').getByText('No projects')).toBeInTheDocument();
    expect(getCard('some_strategy').getByText('backend, frontend')).toBeInTheDocument();
  });

  it('shows a next run tag only for configs with a next run', async () => {
    mockConfigs([
      SeerWorkflowConfigFixture({
        id: '1',
        strategy: 'scheduled_strategy',
        nextFireAt: '2026-10-23T10:00:00Z',
      }),
      SeerWorkflowConfigFixture({
        id: '2',
        strategy: 'unscheduled_strategy',
        nextFireAt: null,
      }),
    ]);

    render(<AutomationsList />, {organization});

    await screen.findByRole('heading', {name: 'scheduled_strategy'});
    expect(getCard('scheduled_strategy').getByText(/Next run/)).toBeInTheDocument();
    expect(
      getCard('unscheduled_strategy').queryByText(/Next run/)
    ).not.toBeInTheDocument();
  });

  it('shows a paused tag in place of the schedule for disabled configs', async () => {
    mockConfigs([
      SeerWorkflowConfigFixture({
        id: '1',
        strategy: 'paused_strategy',
        nextFireAt: '2026-10-23T10:00:00Z',
        enabled: false,
      }),
    ]);

    render(<AutomationsList />, {organization});

    await screen.findByRole('heading', {name: 'paused_strategy'});
    expect(getCard('paused_strategy').getByText('Paused')).toBeInTheDocument();
    expect(getCard('paused_strategy').queryByText(/Next run/)).not.toBeInTheDocument();
  });
  it('shows the creator avatar with a tooltip', async () => {
    mockConfigs([SeerWorkflowConfigFixture({id: '1', createdBy: '7'})]);
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/users/7/`,
      body: UserFixture({id: '7', name: 'Jane Doe', email: 'jane@example.com'}),
    });

    render(<AutomationsList />, {organization});

    const avatar = await screen.findByTestId('letter_avatar-avatar');
    await userEvent.hover(avatar);
    expect(
      await screen.findByText('Created by Jane Doe (jane@example.com)')
    ).toBeInTheDocument();
  });

  it('shows the Sentry icon with a tooltip when there is no creator', async () => {
    mockConfigs([SeerWorkflowConfigFixture({id: '1'})]);

    render(<AutomationsList />, {organization});

    const heading = await screen.findByRole('heading', {name: 'Agentic Triage'});
    expect(screen.queryByTestId('letter_avatar-avatar')).not.toBeInTheDocument();
    await userEvent.hover(heading.nextElementSibling!.lastElementChild!);
    expect(await screen.findByText('Built and maintained by Sentry')).toBeInTheDocument();
  });

  describe('metric automations', () => {
    const detectorsUrl = `/organizations/${organization.slug}/detectors/`;

    function metricConfig(id: string, name: string, monitorIds: number[]) {
      return SeerWorkflowConfigFixture({
        id,
        name,
        strategy: 'breached_metric_investigation',
        monitorIds,
      });
    }

    // The tooltip stays disabled until monitors load, so hover only once
    // they have been fetched
    async function hoverMonitors(text: string, detectorsRequest: jest.Mock) {
      await waitFor(() => expect(detectorsRequest).toHaveBeenCalled());
      await userEvent.hover(screen.getByText(text));
    }

    it('shows a monitor count in place of projects', async () => {
      mockConfigs([metricConfig('1', 'none', []), metricConfig('2', 'some', [1, 2, 3])]);
      MockApiClient.addMockResponse({url: detectorsUrl, body: []});

      render(<AutomationsList />, {organization});

      await screen.findByRole('heading', {name: 'some'});
      expect(getCard('none').getByText('No monitors')).toBeInTheDocument();
      expect(getCard('some').getByText('3 monitors')).toBeInTheDocument();
      expect(getCard('some').queryByText(/projects/)).not.toBeInTheDocument();
    });

    it('fetches the monitors of every card in one request', async () => {
      mockConfigs([
        metricConfig('1', 'first', [2, 1]),
        metricConfig('2', 'second', [1, 3]),
      ]);
      const request = MockApiClient.addMockResponse({
        url: detectorsUrl,
        match: [MockApiClient.matchQuery({id: ['1', '2', '3']})],
        body: [],
      });

      render(<AutomationsList />, {organization});

      await screen.findByRole('heading', {name: 'second'});
      expect(request).toHaveBeenCalledTimes(1);
    });

    it('lists monitor names as links on hover', async () => {
      mockConfigs([metricConfig('1', 'metrics', [1, 2])]);
      const detectorsRequest = MockApiClient.addMockResponse({
        url: detectorsUrl,
        body: [
          MetricDetectorFixture({id: '1', name: 'Error rate'}),
          MetricDetectorFixture({id: '2', name: 'Latency'}),
        ],
      });

      render(<AutomationsList />, {organization});

      await hoverMonitors('2 monitors', detectorsRequest);
      expect((await screen.findByText('Error rate')).closest('a')).toHaveAttribute(
        'href',
        '/organizations/org-slug/monitors/1/'
      );
      expect(screen.getByText('Latency').closest('a')).toHaveAttribute(
        'href',
        '/organizations/org-slug/monitors/2/'
      );
    });

    it('shows five monitors and a remainder count for six or more', async () => {
      const ids = [1, 2, 3, 4, 5, 6, 7];
      mockConfigs([metricConfig('1', 'metrics', ids)]);
      const detectorsRequest = MockApiClient.addMockResponse({
        url: detectorsUrl,
        body: ids.map(id =>
          MetricDetectorFixture({id: String(id), name: `Monitor ${id}`})
        ),
      });

      render(<AutomationsList />, {organization});

      await hoverMonitors('7 monitors', detectorsRequest);
      expect(await screen.findByText('Monitor 5')).toBeInTheDocument();
      expect(screen.queryByText('Monitor 6')).not.toBeInTheDocument();
      expect(screen.getByText('+2 more')).toBeInTheDocument();
    });

    it('does not show the tooltip until monitors load', async () => {
      mockConfigs([metricConfig('1', 'metrics', [1])]);
      MockApiClient.addMockResponse({
        url: detectorsUrl,
        body: [MetricDetectorFixture({id: '1', name: 'Error rate'})],
        asyncDelay: new Promise(() => {}),
      });

      render(<AutomationsList />, {organization});

      await userEvent.hover(await screen.findByText('1 monitor'));
      expect(screen.queryByText('Error rate')).not.toBeInTheDocument();
      expect(screen.queryByRole('dialog', {name: 'Monitors'})).not.toBeInTheDocument();
    });
  });
});
