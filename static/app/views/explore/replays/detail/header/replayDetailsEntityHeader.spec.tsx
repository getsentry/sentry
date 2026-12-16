import {act} from 'react';
import {duration} from 'moment-timezone';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {RawReplayErrorFixture} from 'sentry-fixture/replay/error';
import {ReplayNavigateEventFixture} from 'sentry-fixture/replay/helpers';
import {RRWebInitFrameEventsFixture} from 'sentry-fixture/replay/rrweb';
import {
  ArchivedReplayRecordFixture,
  ReplayRecordFixture,
} from 'sentry-fixture/replayRecord';

import {initializeOrg} from 'sentry-test/initializeOrg';
import {
  render,
  renderHookWithProviders,
  screen,
  userEvent,
  waitFor,
} from 'sentry-test/reactTestingLibrary';

import {DateTimeProvider} from '@sentry/scraps/dateTime';

import type {ReplayPrefs} from 'sentry/components/replays/preferences/replayPreferences';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import type {HydratedReplayRecord} from 'sentry/types/replay';
import {useLoadReplayReader} from 'sentry/utils/replays/hooks/useLoadReplayReader';
import {ReplayPreferencesContextProvider} from 'sentry/utils/replays/playback/providers/replayPreferencesContext';
import {ReplayReader} from 'sentry/utils/replays/replayReader';

import {ReplayDetailsEntityHeader} from './replayDetailsEntityHeader';

const {organization, project} = initializeOrg({organization: OrganizationFixture({})});

function replayRecordFixture(replayRecord?: Partial<HydratedReplayRecord>) {
  return ReplayRecordFixture({...replayRecord, project_id: project.id});
}

/**
 * The reader result in the shape `useLoadReplayReader` actually returns, so a
 * test that declares one state cannot drift from what the component consumes.
 */
function readerResultFixture(
  overrides: Partial<ReturnType<typeof useLoadReplayReader>> = {}
): ReturnType<typeof useLoadReplayReader> {
  return {
    attachments: [],
    errors: [],
    feedbackEvents: [],
    fetchError: undefined,
    attachmentError: undefined,
    isError: false,
    isPending: false,
    status: 'success',
    onRetry: jest.fn(),
    projectSlug: project.slug,
    replay: null,
    replayId: '',
    replayRecord: undefined,
    ...overrides,
  };
}

jest.useFakeTimers();
describe('ReplayDetailsEntityHeader', () => {
  beforeEach(() => {
    MockApiClient.clearMockResponses();
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/projects/`,
      body: [project],
    });
    ProjectsStore.loadInitialData([project]);
  });

  function mockViewedBy(replayId: string) {
    return MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/replays/${replayId}/viewed-by/`,
      body: {data: {viewed_by: []}},
    });
  }

  it('shows the archived header through the same precedence as the body', () => {
    const replayRecord = ArchivedReplayRecordFixture();

    render(
      <ReplayDetailsEntityHeader readerResult={readerResultFixture({replayRecord})} />
    );

    // Routed by ReplayLoadingState rather than an early return, so the header
    // and the body below it cannot disagree about which state won.
    expect(
      screen.getByRole('heading', {name: 'Session replay, Deleted Replay'})
    ).toBeInTheDocument();
  });

  it('keeps the playlist and its referrer in click and error links', () => {
    const replayRecord = replayRecordFixture();
    mockViewedBy(replayRecord.id);
    const query = {
      referrer: 'transactionReplays',
      project: ['1', '2'],
      environment: ['prod', 'test'],
      playlistStart: '2026-01-01T00:00:00',
      playlistEnd: '2026-01-02T00:00:00',
      t_main: 'network',
      f_n_method: ['GET', 'POST'],
    };
    render(
      <ReplayDetailsEntityHeader
        readerResult={readerResultFixture({
          replayRecord,
          replay: ReplayReader.factory({
            replayRecord,
            errors: [],
            fetching: false,
            attachments: RRWebInitFrameEventsFixture({
              timestamp: new Date(replayRecord.started_at),
            }),
          }),
        })}
      />,
      {organization, initialRouterConfig: {location: {pathname: '/replays/id/', query}}}
    );

    for (const name of ['Dead Clicks', 'Rage Clicks', 'Errors']) {
      const {href} = screen.getByRole<HTMLAnchorElement>('link', {name});
      const {searchParams} = new URL(href);
      expect(searchParams.getAll('project')).toEqual(query.project);
      expect(searchParams.getAll('environment')).toEqual(query.environment);
      expect(searchParams.get('playlistStart')).toBe(query.playlistStart);
      expect(searchParams.get('playlistEnd')).toBe(query.playlistEnd);
      expect(searchParams.get('referrer')).toBe(query.referrer);
      expect(searchParams.get('t_main')).toBe(
        name === 'Errors' ? 'errors' : 'breadcrumbs'
      );
      expect(searchParams.get('f_b_type')).toBe(name === 'Errors' ? null : 'rageOrDead');
      expect(searchParams.has('f_n_method')).toBe(false);
    }
  });

  it('links the title to the replay index filtered by the user', () => {
    const replayRecord = replayRecordFixture({
      user: {
        id: '7',
        username: '',
        email: 'me@example.com',
        ip: '127.0.0.1',
        display_name: 'me@example.com',
      },
    });
    mockViewedBy(replayRecord.id);

    render(
      <ReplayDetailsEntityHeader
        readerResult={readerResultFixture({replayRecord, isPending: true})}
      />,
      {organization}
    );

    const link = screen.getByRole('link', {name: 'Replay user, me@example.com'});
    const href = decodeURIComponent(link.getAttribute('href') ?? '');

    // Email over id: both are indexed, and the email is the filter a person
    // reading the index can recognise.
    expect(href).toContain(`/organizations/${organization.slug}/explore/replays/`);
    expect(href).toContain('query=user.email:"me@example.com"');
    expect(href).toContain(`project=${project.id}`);
  });

  it('escapes a quote in the value it filters by', () => {
    // A quoted local part is legal in an address, and `user.id` is whatever
    // the SDK was handed. Unescaped, the quote closes the filter early and
    // the index receives a malformed query.
    const replayRecord = replayRecordFixture({
      user: {
        id: '7',
        username: '',
        email: 'odd"name@example.com',
        ip: '127.0.0.1',
        display_name: 'odd"name@example.com',
      },
    });
    mockViewedBy(replayRecord.id);

    render(
      <ReplayDetailsEntityHeader
        readerResult={readerResultFixture({replayRecord, isPending: true})}
      />,
      {organization}
    );

    const link = screen.getByRole('link', {name: 'Replay user, odd"name@example.com'});
    expect(decodeURIComponent(link.getAttribute('href') ?? '')).toContain(
      'query=user.email:"odd\\"name@example.com"'
    );
  });

  it('falls back to the user id when there is no email', () => {
    const replayRecord = replayRecordFixture({
      user: {
        id: '7',
        username: '',
        email: '',
        ip: '127.0.0.1',
        display_name: 'Anonymous User',
      },
    });
    mockViewedBy(replayRecord.id);

    render(
      <ReplayDetailsEntityHeader
        readerResult={readerResultFixture({replayRecord, isPending: true})}
      />,
      {organization}
    );

    const link = screen.getByRole('link', {name: 'Replay user, Anonymous User'});
    expect(decodeURIComponent(link.getAttribute('href') ?? '')).toContain(
      'query=user.id:"7"'
    );
  });

  it('leaves the title as plain text when there is nothing to filter on', () => {
    // The fixture's default user carries only an IP, which the index cannot
    // be filtered by.
    const replayRecord = replayRecordFixture();
    mockViewedBy(replayRecord.id);

    render(
      <ReplayDetailsEntityHeader
        readerResult={readerResultFixture({replayRecord, isPending: true})}
      />,
      {organization}
    );

    expect(screen.getByRole('heading', {name: /Replay user/})).toBeInTheDocument();
    expect(screen.queryByRole('link', {name: /Replay user/})).not.toBeInTheDocument();
  });

  it('reads viewers from the project slug, the key useMarkReplayViewed refetches', async () => {
    const replayRecord = replayRecordFixture();
    const viewedBy = mockViewedBy(replayRecord.id);

    render(
      <ReplayDetailsEntityHeader readerResult={readerResultFixture({replayRecord})} />,
      {organization}
    );

    // Keyed on the id instead, this request would still reach the same
    // endpoint but under a query key the mutation's refetch cannot match, so
    // the stack would not pick up the current user after they watch.
    await waitFor(() => expect(viewedBy).toHaveBeenCalled());
  });

  it.each<[ReplayPrefs['timestampType'], string]>([
    ['relative', '5min ago'],
    ['absolute', 'Jun 8, 2025 9:05:09 PM PDT'],
  ])(
    'draws the start time as the %s timestamp preference asks',
    (timestampType, text) => {
      jest.setSystemTime(new Date('2025-06-09T04:10:09Z'));
      const replayRecord = replayRecordFixture({
        started_at: new Date('2025-06-09T04:05:09Z'),
      });
      mockViewedBy(replayRecord.id);
      const prefs: ReplayPrefs = {
        isSkippingInactive: true,
        playbackSpeed: 1,
        timestampType,
      };

      // Pending renders the header from the replay record without a full reader.
      render(
        <DateTimeProvider value={{timezone: 'America/Los_Angeles', clock: '12'}}>
          <ReplayPreferencesContextProvider
            prefsStrategy={{_prefs: prefs, get: () => prefs, set: () => {}}}
          >
            <ReplayDetailsEntityHeader
              readerResult={readerResultFixture({replayRecord, isPending: true})}
            />
          </ReplayPreferencesContextProvider>
        </DateTimeProvider>,
        {organization}
      );

      expect(screen.getByText(text)).toBeInTheDocument();
    }
  );

  it('holds the stats while the reader is still pending', () => {
    const replayRecord = replayRecordFixture({count_dead_clicks: 1});
    mockViewedBy(replayRecord.id);

    render(
      <ReplayDetailsEntityHeader
        // The window ReplayLoadingState routes to renderLoading: the record
        // has landed, attachments and errors have not.
        readerResult={readerResultFixture({replayRecord, isPending: true})}
      />,
      {organization}
    );

    // The title comes off the record, so it is live.
    expect(screen.getByRole('heading', {name: /Replay user/})).toBeInTheDocument();

    // The counts do not. Asserting them here would show "Errors 0" before the
    // error pages land, and the click stats on a replay that has none.
    expect(screen.queryByRole('link', {name: /Errors/})).not.toBeInTheDocument();
    expect(screen.queryByRole('link', {name: /Dead Clicks/})).not.toBeInTheDocument();
    expect(screen.getByRole('banner')).toHaveAttribute('aria-busy', 'true');
  });

  it('breaks the error count down by project from the count, not the link', async () => {
    const replayRecord = replayRecordFixture();
    mockViewedBy(replayRecord.id);
    const timestamp = new Date(replayRecord.started_at);
    const errors = [
      RawReplayErrorFixture({timestamp, id: 'e1', 'project.name': 'backend'}),
      RawReplayErrorFixture({timestamp, id: 'e2', 'project.name': 'backend'}),
      RawReplayErrorFixture({timestamp, id: 'e3', 'project.name': 'frontend'}),
    ];

    render(
      <ReplayDetailsEntityHeader
        readerResult={readerResultFixture({
          replayRecord,
          errors,
          replay: ReplayReader.factory({
            replayRecord,
            errors,
            fetching: false,
            attachments: RRWebInitFrameEventsFixture({timestamp}),
          }),
        })}
      />,
      {organization}
    );

    // The breakdown describes the number, so the number is its trigger. The
    // link only navigates.
    const link = screen.getByRole('link', {name: 'Errors'});
    await userEvent.hover(link, {delay: null});
    expect(screen.queryByText('frontend')).not.toBeInTheDocument();

    await userEvent.unhover(link, {delay: null});
    await userEvent.hover(screen.getByText('3'), {delay: null});
    expect(await screen.findByText('backend')).toBeInTheDocument();
    expect(screen.getByText('frontend')).toBeInTheDocument();
  });

  it('should show LIVE badge when last received segment is within 5 minutes', async () => {
    const startedAt = new Date(Date.now() - 1000);
    const finishedAt = new Date(Date.now());

    const replayRecord = replayRecordFixture({
      started_at: startedAt,
      finished_at: finishedAt,
      count_errors: 0,
      count_segments: 1,
      error_ids: [],
    });
    mockViewedBy(replayRecord.id);
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/replays/${replayRecord.id}/`,
      body: {data: replayRecord},
    });

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/`,
      body: {data: []},
      headers: {
        Link: [
          '<http://localhost/?cursor=0:0:1>; rel="previous"; results="false"; cursor="0:1:0"',
          '<http://localhost/?cursor=0:2:0>; rel="next"; results="false"; cursor="0:1:0"',
        ].join(','),
      },
    });

    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/replays/${replayRecord.id}/recording-segments/`,
      body: [RRWebInitFrameEventsFixture({timestamp: startedAt})],
      match: [(_url, options) => options.query?.cursor === '0:0:0'],
    });

    const {result} = renderHookWithProviders(useLoadReplayReader, {
      organization,
      initialProps: {
        orgSlug: organization.slug,
        replaySlug: `${project.slug}:${replayRecord.id}`,
      },
    });

    await waitFor(() =>
      expect(result.current.replayRecord?.count_segments).toBeDefined()
    );

    render(<ReplayDetailsEntityHeader readerResult={result.current} />, {organization});

    expect(screen.getByText('Live')).toBeVisible();
  });

  it('should hide LIVE badge when last received segment is more than 5 minutes ago', async () => {
    const now = Date.now();
    const startedAt = new Date(now - 1000);
    const finishedAt = new Date(now);

    const replayRecord = replayRecordFixture({
      started_at: startedAt,
      finished_at: finishedAt,
      duration: duration(1, 'seconds'),
      count_errors: 0,
      count_segments: 1,
      error_ids: [],
    });
    mockViewedBy(replayRecord.id);
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/replays/${replayRecord.id}/`,
      body: {data: replayRecord},
    });

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/`,
      body: {data: []},
      headers: {
        Link: [
          '<http://localhost/?cursor=0:0:1>; rel="previous"; results="false"; cursor="0:1:0"',
          '<http://localhost/?cursor=0:2:0>; rel="next"; results="false"; cursor="0:1:0"',
        ].join(','),
      },
    });

    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/replays/${replayRecord.id}/recording-segments/`,
      body: [
        RRWebInitFrameEventsFixture({timestamp: startedAt}),
        ReplayNavigateEventFixture({startTimestamp: startedAt, endTimestamp: finishedAt}),
      ],
      match: [(_url, options) => options.query?.cursor === '0:0:0'],
    });

    const {result} = renderHookWithProviders(useLoadReplayReader, {
      organization,
      initialProps: {
        orgSlug: organization.slug,
        replaySlug: `${project.slug}:${replayRecord.id}`,
      },
    });

    await waitFor(() =>
      expect(result.current.replayRecord?.count_segments).toBeDefined()
    );

    render(<ReplayDetailsEntityHeader readerResult={result.current} />, {organization});

    // Live badge should be visible initially
    expect(screen.getByText('Live')).toBeVisible();

    // let 5 minutes and 1/1000 second pass
    await act(async () => jest.advanceTimersByTimeAsync(5 * 60 * 1000 + 1));

    expect(screen.queryByText('Live')).not.toBeInTheDocument();
  });
});
