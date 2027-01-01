import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';

import {render, screen, userEvent, within} from 'sentry-test/reactTestingLibrary';

import {FAILURE_FIELDS, ISSUE_VOLUME_FIELDS} from './queries';
import ProjectSymbolicationErrors from '.';

describe('ProjectSymbolicationErrors', () => {
  const organization = OrganizationFixture({features: ['symbolication-errors-page']});
  const project = ProjectFixture();
  const eventsUrl = `/organizations/${organization.slug}/events/`;
  const statsUrl = `/organizations/${organization.slug}/events-stats/`;

  const initialRouterConfig = {
    location: {
      pathname: `/settings/${organization.slug}/projects/${project.slug}/symbolication-errors/`,
    },
  };

  function mockFailures(body: unknown) {
    return MockApiClient.addMockResponse({
      url: eventsUrl,
      match: [MockApiClient.matchQuery({field: FAILURE_FIELDS})],
      body,
    });
  }

  beforeEach(() => {
    MockApiClient.addMockResponse({url: statsUrl, body: {data: []}});
    MockApiClient.addMockResponse({url: eventsUrl, body: {data: []}});
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/issues/`,
      body: [{id: '1', status: 'unresolved'}],
    });
    MockApiClient.addMockResponse({
      url: statsUrl,
      match: [MockApiClient.matchQuery({dataset: 'errors', topEvents: 10})],
      body: {
        'PROJ-1': {
          data: [
            [1700000000, [{count: 10}]],
            [1700003600, [{count: 20}]],
          ],
          order: 0,
        },
      },
    });
    MockApiClient.addMockResponse({
      url: statsUrl,
      match: [MockApiClient.matchQuery({dataset: 'processing_errors', topEvents: 10})],
      body: {
        '1,native_missing_dsym': {
          data: [
            [1700000000, [{count: 4}]],
            [1700003600, [{count: 6}]],
          ],
          order: 0,
        },
      },
    });
    MockApiClient.addMockResponse({
      url: eventsUrl,
      match: [MockApiClient.matchQuery({field: ISSUE_VOLUME_FIELDS})],
      body: {data: [{'issue.id': 1, issue: 'PROJ-1', 'count()': 250}]},
    });
    mockFailures({
      data: [
        {
          group_id: 1,
          title: 'EXC_BAD_ACCESS in main',
          error_type: 'native_missing_dsym',
          'count_unique(event_id)': 100,
        },
      ],
    });
  });

  it('lists the issues with their volumes and failure trend', async () => {
    render(<ProjectSymbolicationErrors />, {
      organization,
      outletContext: {project},
      initialRouterConfig,
    });

    expect(
      await screen.findByRole('link', {name: 'EXC_BAD_ACCESS in main'})
    ).toHaveAttribute('href', `/organizations/${organization.slug}/issues/1/`);
    // jsdom applies no container queries, so the cause and the fix button show
    // in the wide layout and in the narrow layout.
    expect(screen.getAllByText('Missing debug file')).toHaveLength(2);
    expect(screen.getAllByRole('link', {name: 'Upload debug files'})[0]).toHaveAttribute(
      'href',
      `/settings/${organization.slug}/projects/${project.slug}/debug-symbols/`
    );
    expect(await screen.findByText('PROJ-1')).toBeInTheDocument();
    expect(await screen.findByText('100 / 250')).toBeInTheDocument();
    expect(
      await screen.findByRole('img', {name: 'Symbolication failure trend, peak 6'})
    ).toBeInTheDocument();
  });

  it('opens the fix steps of a row', async () => {
    MockApiClient.addMockResponse({
      url: eventsUrl,
      match: [MockApiClient.matchQuery({field: ['release', 'count_unique(event_id)']})],
      body: {data: [{release: 'app@1.2.3', 'count_unique(event_id)': 80}]},
    });
    MockApiClient.addMockResponse({
      url: eventsUrl,
      match: [MockApiClient.matchQuery({field: ['event_id']})],
      body: {data: [{event_id: 'abc123'}]},
    });
    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/files/dsyms/`,
      match: [MockApiClient.matchQuery({debug_id: 'abc-def'})],
      body: [{id: '1'}],
    });
    MockApiClient.addMockResponse({
      url: eventsUrl,
      match: [
        MockApiClient.matchQuery({
          field: ['file_name', 'debug_id', 'count_unique(event_id)'],
        }),
      ],
      body: {
        data: [
          {
            file_name: '/usr/lib/libgame.so',
            debug_id: 'abc-def',
            'count_unique(event_id)': 7,
          },
          {file_name: null, debug_id: null, 'count_unique(event_id)': 3},
        ],
      },
    });

    render(<ProjectSymbolicationErrors />, {
      organization,
      outletContext: {project},
      initialRouterConfig,
    });

    const [fixButton] = await screen.findAllByRole('button', {name: 'How to fix'});
    await userEvent.click(fixButton!);

    const drawer = await screen.findByRole('complementary', {
      name: 'Symbolication failure details',
    });
    expect(
      await within(drawer).findByRole('link', {name: 'app@1.2.3'})
    ).toBeInTheDocument();
    expect(
      within(drawer).getByText(
        `SENTRY_ORG=${organization.slug} SENTRY_PROJECT=${project.slug} sentry debug-files upload <path-to-debug-files>`
      )
    ).toBeInTheDocument();
    expect(
      await within(drawer).findByRole('link', {name: 'EXC_BAD_ACCESS in main'})
    ).toHaveAttribute(
      'href',
      `/organizations/${organization.slug}/issues/1/events/abc123/`
    );
    expect(await within(drawer).findByText('/usr/lib/libgame.so')).toBeInTheDocument();
    expect(within(drawer).getByText('abc-def')).toBeInTheDocument();
    expect(await within(drawer).findByText('Uploaded')).toBeInTheDocument();
    expect(
      within(drawer).getByRole('button', {name: 'Reprocess Events'})
    ).toBeInTheDocument();

    const writeText = jest.fn().mockResolvedValue(undefined);
    Object.assign(navigator, {clipboard: {writeText}});
    await userEvent.click(
      within(drawer).getByRole('button', {name: 'Copy Prompt for AI Agent'})
    );

    const prompt = writeText.mock.calls[0][0];
    expect(prompt).toContain('Cause: Missing debug file (`native_missing_dsym`)');
    expect(prompt).toContain('Affected releases: app@1.2.3 (80 events)');
    expect(prompt).toContain('Sample event ID: abc123');
    expect(prompt).toContain(
      `SENTRY_ORG=${organization.slug} SENTRY_PROJECT=${project.slug} sentry debug-files upload`
    );
  });

  it('marks an issue that is reprocessing', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/issues/`,
      body: [
        {
          id: '1',
          status: 'reprocessing',
          statusDetails: {pendingEvents: 4, info: {totalEvents: 6}},
        },
      ],
    });

    render(<ProjectSymbolicationErrors />, {
      organization,
      outletContext: {project},
      initialRouterConfig,
    });

    expect(await screen.findByText('Reprocessing: 2 of 6 events')).toBeInTheDocument();
  });

  it('applies the filters of the URL to the failures', async () => {
    const failures = MockApiClient.addMockResponse({
      url: eventsUrl,
      match: [
        MockApiClient.matchQuery({
          field: FAILURE_FIELDS,
          query: 'error_type:native_missing_dsym environment:"prod" release:"app@1.2.3"',
        }),
      ],
      body: {data: []},
    });

    render(<ProjectSymbolicationErrors />, {
      organization,
      outletContext: {project},
      initialRouterConfig: {
        location: {
          pathname: initialRouterConfig.location.pathname,
          query: {
            cause: 'native_missing_dsym',
            environment: 'prod',
            release: 'app@1.2.3',
          },
        },
      },
    });

    expect(
      await screen.findByText('No symbolication errors match the filters.')
    ).toBeInTheDocument();
    expect(failures).toHaveBeenCalled();
  });

  it('shows the empty state when no errors exist', async () => {
    mockFailures({data: []});

    render(<ProjectSymbolicationErrors />, {
      organization,
      outletContext: {project},
      initialRouterConfig,
    });

    expect(
      await screen.findByText(
        'Every event in the last 30 days symbolicated without errors.'
      )
    ).toBeInTheDocument();
  });

  it('shows a 404 without the flag', () => {
    render(<ProjectSymbolicationErrors />, {
      organization: OrganizationFixture(),
      outletContext: {project},
      initialRouterConfig,
    });

    expect(screen.getByText('404 — Page not found.')).toBeInTheDocument();
    expect(screen.queryByText('Symbolication Errors')).not.toBeInTheDocument();
  });
});
