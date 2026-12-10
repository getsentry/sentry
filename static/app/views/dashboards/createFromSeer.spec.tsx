import * as Sentry from '@sentry/react';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';

import {
  act,
  cleanup,
  render,
  screen,
  userEvent,
  waitFor,
} from 'sentry-test/reactTestingLibrary';

import {ProjectsStore} from 'sentry/stores/projectsStore';

import CreateFromSeer from './createFromSeer';

const SEER_RUN_ID = 123;
const SEER_API_URL = `/organizations/org-slug/seer/explorer-chat/${SEER_RUN_ID}/`;

const MOCKED_COMPLETED_SESSION = {
  session: {
    run_id: SEER_RUN_ID,
    status: 'completed',
    updated_at: new Date().toISOString(),
    blocks: [
      {
        id: 'block-1',
        message: {content: 'Build me a dashboard', role: 'user'},
        timestamp: new Date().toISOString(),
        artifacts: [],
      },
      {
        id: 'block-2',
        message: {content: 'Here is your dashboard', role: 'assistant'},
        timestamp: new Date().toISOString(),
        artifacts: [
          {
            key: 'dashboard',
            reason: 'generated',
            data: {
              title: 'Test Dashboard',
              widgets: [
                {
                  title: 'Error Count',
                  display_type: 'line',
                  widget_type: 'error-events',
                  queries: [
                    {
                      name: '',
                      conditions: '',
                      fields: ['count()'],
                      columns: [],
                      aggregates: ['count()'],
                      orderby: '',
                    },
                  ],
                  layout: {x: 0, y: 0, w: 4, h: 2, min_h: 2},
                },
              ],
            },
          },
        ],
      },
    ],
  },
};

const MOCKED_PROCESSING_SESSION = {
  session: {
    run_id: SEER_RUN_ID,
    status: 'processing',
    updated_at: new Date().toISOString(),
    blocks: [],
  },
};

function completedSessionWithWidgetTitle(widgetTitle: string, updatedAt: string) {
  const [userBlock, assistantBlock] = MOCKED_COMPLETED_SESSION.session.blocks;
  const [artifact] = assistantBlock!.artifacts;
  return {
    session: {
      ...MOCKED_COMPLETED_SESSION.session,
      updated_at: updatedAt,
      blocks: [
        userBlock,
        {
          ...assistantBlock,
          artifacts: [
            {
              ...artifact,
              data: {
                ...artifact!.data,
                widgets: [{...artifact!.data.widgets[0], title: widgetTitle}],
              },
            },
          ],
        },
      ],
    },
  };
}

function widgetErrorReports() {
  return jest
    .mocked(Sentry.captureMessage)
    .mock.calls.filter(
      ([message]) => message === 'Generated dashboard widget query error'
    );
}

describe('CreateFromSeer', () => {
  const organization = OrganizationFixture();

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    ProjectsStore.loadInitialData([ProjectFixture()]);

    MockApiClient.addMockResponse({url: '/organizations/org-slug/members/', body: []});
    MockApiClient.addMockResponse({url: '/organizations/org-slug/tags/', body: []});
    MockApiClient.addMockResponse({url: '/organizations/org-slug/releases/', body: []});
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/measurements-meta/',
      body: [],
    });
    MockApiClient.addMockResponse({url: '/organizations/org-slug/users/', body: []});
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/trace-items/attributes/',
      body: [],
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/dashboards/',
      method: 'POST',
      body: {},
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-timeseries/',
      body: {timeSeries: []},
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/releases/stats/',
      method: 'GET',
      body: [],
    });
  });

  it('pushes the run id into the URL while keeping other params when a prompt is generated', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/dashboards/generate/',
      method: 'POST',
      body: {run_id: String(SEER_RUN_ID)},
    });
    MockApiClient.addMockResponse({url: SEER_API_URL, body: MOCKED_PROCESSING_SESSION});
    const onNuqsUrlUpdate = jest.fn();

    const {router} = render(<CreateFromSeer />, {
      organization,
      onNuqsUrlUpdate,
      initialRouterConfig: {
        location: {
          pathname: '/organizations/org-slug/dashboards/new/from-seer/',
          query: {project: '1'},
        },
      },
    });

    await userEvent.type(
      screen.getByPlaceholderText(/Add details like what you are looking for/),
      'errors by browser'
    );
    await userEvent.click(screen.getByRole('button', {name: 'Generate'}));

    expect(
      await screen.findByRole('heading', {name: 'Generating Dashboard'})
    ).toBeInTheDocument();
    expect(router.location.query).toEqual({project: '1', seerRunId: String(SEER_RUN_ID)});
    expect(onNuqsUrlUpdate).toHaveBeenLastCalledWith(
      expect.objectContaining({options: expect.objectContaining({history: 'push'})})
    );
  });

  it('shows loading state while session is processing', () => {
    MockApiClient.addMockResponse({url: SEER_API_URL, body: MOCKED_PROCESSING_SESSION});

    render(<CreateFromSeer />, {
      organization,
      initialRouterConfig: {
        location: {
          pathname: '/organizations/org-slug/dashboards/from-seer/',
          query: {seerRunId: String(SEER_RUN_ID)},
        },
      },
    });

    expect(
      screen.getByRole('heading', {name: 'Generating Dashboard'})
    ).toBeInTheDocument();
  });

  it('renders dashboard and chat panel when session is completed', async () => {
    MockApiClient.addMockResponse({url: SEER_API_URL, body: MOCKED_COMPLETED_SESSION});

    render(<CreateFromSeer />, {
      organization,
      initialRouterConfig: {
        location: {
          pathname: '/organizations/org-slug/dashboards/from-seer/',
          query: {seerRunId: String(SEER_RUN_ID)},
        },
      },
    });

    expect(await screen.findByText('Test Dashboard')).toBeInTheDocument();
    expect(
      await screen.findByPlaceholderText('Ask Seer to modify this dashboard...')
    ).toBeInTheDocument();
  });

  it('sends user input message to seer through the chat panel', async () => {
    MockApiClient.addMockResponse({url: SEER_API_URL, body: MOCKED_COMPLETED_SESSION});

    const postMock = MockApiClient.addMockResponse({
      url: SEER_API_URL,
      method: 'POST',
      body: {},
    });

    render(<CreateFromSeer />, {
      organization,
      initialRouterConfig: {
        location: {
          pathname: '/organizations/org-slug/dashboards/from-seer/',
          query: {seerRunId: String(SEER_RUN_ID)},
        },
      },
    });

    const textarea = await screen.findByPlaceholderText(
      'Ask Seer to modify this dashboard...'
    );
    await userEvent.click(textarea);
    await userEvent.type(textarea, 'Add an error rate widget{Enter}');

    await waitFor(() => {
      expect(postMock).toHaveBeenCalledWith(
        SEER_API_URL,
        expect.objectContaining({
          method: 'POST',
          data: {query: 'Add an error rate widget'},
        })
      );
    });
  });

  it('saves charts at the minimum height when Seer generates them too short', async () => {
    const [userBlock, assistantBlock] = MOCKED_COMPLETED_SESSION.session.blocks;
    const [artifact] = assistantBlock!.artifacts;
    const [lineWidget] = artifact!.data.widgets;
    MockApiClient.addMockResponse({
      url: SEER_API_URL,
      body: {
        session: {
          ...MOCKED_COMPLETED_SESSION.session,
          blocks: [
            userBlock,
            {
              ...assistantBlock,
              artifacts: [
                {
                  ...artifact,
                  data: {
                    ...artifact!.data,
                    widgets: [
                      {
                        ...lineWidget,
                        title: 'Short Bar',
                        display_type: 'bar',
                        layout: {x: 0, y: 0, w: 2, h: 1, min_h: 1},
                      },
                      {...lineWidget, layout: {x: 0, y: 1, w: 2, h: 2, min_h: 2}},
                    ],
                  },
                },
              ],
            },
          ],
        },
      },
    });
    const createMock = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/dashboards/',
      method: 'POST',
      body: {id: '1'},
    });

    render(<CreateFromSeer />, {
      organization,
      initialRouterConfig: {
        location: {
          pathname: '/organizations/org-slug/dashboards/from-seer/',
          query: {seerRunId: String(SEER_RUN_ID)},
        },
      },
    });

    await userEvent.click(await screen.findByRole('button', {name: 'Save and Finish'}));

    await waitFor(() => {
      expect(createMock).toHaveBeenCalledWith(
        '/organizations/org-slug/dashboards/',
        expect.objectContaining({
          query: expect.not.objectContaining({validateOnly: '1'}),
          data: expect.objectContaining({
            widgets: [
              expect.objectContaining({
                title: 'Short Bar',
                layout: expect.objectContaining({x: 0, y: 0, h: 2, minH: 2}),
              }),
              expect.objectContaining({
                title: 'Error Count',
                layout: expect.objectContaining({x: 0, y: 2, h: 2, minH: 2}),
              }),
            ],
          }),
        })
      );
    });
  });

  describe('widget query error reporting', () => {
    const widgetQueryError = /events-timeseries/;
    const routerConfig = {
      location: {
        pathname: '/organizations/org-slug/dashboards/from-seer/',
        query: {seerRunId: String(SEER_RUN_ID)},
      },
    };

    beforeEach(() => {
      jest.useFakeTimers();
      jest.mocked(Sentry.captureMessage).mockClear();
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/events-timeseries/',
        statusCode: 400,
        body: {},
      });
    });

    afterEach(async () => {
      try {
        cleanup();
        await act(() => jest.runOnlyPendingTimersAsync());
      } finally {
        jest.useRealTimers();
      }
    });

    it('reports widget errors once the session settles', async () => {
      MockApiClient.addMockResponse({url: SEER_API_URL, body: MOCKED_COMPLETED_SESSION});

      render(<CreateFromSeer />, {organization, initialRouterConfig: routerConfig});

      expect(await screen.findByText(widgetQueryError)).toBeInTheDocument();
      expect(widgetErrorReports()).toHaveLength(0);

      await act(() => jest.advanceTimersByTimeAsync(6000));

      expect(widgetErrorReports()).toEqual([
        [
          'Generated dashboard widget query error',
          {extra: {widget_title: 'Error Count', error_message: expect.any(String)}},
        ],
      ]);
    });

    it('does not report errors from a dashboard that the completion hook replaces', async () => {
      const brokenSession = completedSessionWithWidgetTitle(
        'Broken Widget',
        '2026-01-01T00:00:00Z'
      );
      const fixedSession = completedSessionWithWidgetTitle(
        'Fixed Widget',
        '2026-01-01T00:01:00Z'
      );
      let currentSession: unknown = MOCKED_PROCESSING_SESSION;
      MockApiClient.addMockResponse({url: SEER_API_URL, body: () => currentSession});

      render(<CreateFromSeer />, {organization, initialRouterConfig: routerConfig});

      currentSession = brokenSession;
      await act(() => jest.advanceTimersByTimeAsync(500));
      expect(await screen.findByText('Broken Widget')).toBeInTheDocument();
      expect(await screen.findByText(widgetQueryError)).toBeInTheDocument();

      currentSession = MOCKED_PROCESSING_SESSION;
      await act(() => jest.advanceTimersByTimeAsync(1000));
      expect(
        await screen.findByRole('heading', {name: 'Generating Dashboard'})
      ).toBeInTheDocument();

      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/events-timeseries/',
        body: {timeSeries: []},
      });
      currentSession = fixedSession;
      await act(() => jest.advanceTimersByTimeAsync(500));
      expect(await screen.findByText('Fixed Widget')).toBeInTheDocument();

      await act(() => jest.advanceTimersByTimeAsync(6000));

      expect(widgetErrorReports()).toHaveLength(0);
    });
  });
});
