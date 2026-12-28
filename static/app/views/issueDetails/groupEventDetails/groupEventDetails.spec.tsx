import {QueryClientProvider} from '@tanstack/react-query';
import {AutofixSetupFixture} from 'sentry-fixture/autofixSetupFixture';
import {EventFixture} from 'sentry-fixture/event';
import {FrameFixture} from 'sentry-fixture/frame';
import {GroupFixture} from 'sentry-fixture/group';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';
import {SourceMapDebugResponseFixture} from 'sentry-fixture/sourceMapDebug';

import {makeTestQueryClient} from 'sentry-test/queryClient';
import {
  act,
  render,
  screen,
  userEvent,
  waitFor,
  within,
  type RouterConfig,
} from 'sentry-test/reactTestingLibrary';

import type {SourceMapDebugResponse} from 'sentry/components/events/interfaces/crashContent/exception/useSourceMapDebuggerData';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import type {Event} from 'sentry/types/event';
import {EntryType} from 'sentry/types/event';
import type {Group} from 'sentry/types/group';
import {
  GroupActivityType,
  GroupStatus,
  IssueCategory,
  IssueType,
} from 'sentry/types/group';
import type {Organization} from 'sentry/types/organization';
import type {Project} from 'sentry/types/project';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {GroupIdProvider} from 'sentry/views/issueDetails/groupIdContext';
import {groupEventApiOptions} from 'sentry/views/issueDetails/utils';
import type {TraceTree} from 'sentry/views/performance/traceDetails/traceModels/traceTree';
import {
  makeEAPError,
  makeEAPOccurrence,
  makeEAPSpan,
} from 'sentry/views/performance/traceDetails/traceModels/traceTreeTestUtils';

import GroupEventDetails from './groupEventDetails';

const TRACE_ID = '797cda4e24844bdc90e0efe741616047';

function GroupEventDetailsWithProvider({groupId}: {groupId: string}) {
  return (
    <GroupIdProvider groupId={groupId}>
      <GroupEventDetails />
    </GroupIdProvider>
  );
}

const makeDefaultMockData = (
  organization?: Organization,
  project?: Project,
  query?: Record<string, string | string[]>
): {
  event: Event;
  group: Group;
  initialRouterConfig: RouterConfig;
  organization: Organization;
  project: Project;
} => {
  const group = GroupFixture();
  const org = organization ?? OrganizationFixture();

  return {
    project: project ?? ProjectFixture(),
    organization: org,
    initialRouterConfig: {
      location: {
        pathname: `/organizations/${org.slug}/issues/${group.id}/`,
        query: query ?? {},
      },
      route: '/organizations/:orgId/issues/:groupId/',
    },
    group,
    event: EventFixture({
      size: 1,
      dateCreated: '2019-03-20T00:00:00.000Z',
      errors: [],
      entries: [],
      tags: [
        {key: 'environment', value: 'dev'},
        {key: 'mechanism', value: 'ANR'},
      ],
      contexts: {
        app: {
          app_start_time: '2021-08-31T15:14:21Z',
          device_app_hash: '0b77c3f2567d65fe816e1fa7013779fbe3b51633',
          build_type: 'test',
          app_identifier: 'io.sentry.sample.iOS-Swift',
          app_name: 'iOS-Swift',
          app_version: '7.2.3',
          app_build: '390',
          app_id: 'B2690307-FDD1-3D34-AA1E-E280A9C2406C',
          type: 'app',
        },
        device: {
          family: 'iOS',
          model: 'iPhone13,4',
          model_id: 'D54pAP',
          memory_size: 5987008512,
          free_memory: 154435584,
          usable_memory: 4706893824,
          storage_size: 127881465856,
          boot_time: '2021-08-29T06:05:51Z',
          timezone: 'CEST',
          type: 'device',
        },
        os: {
          name: 'iOS',
          version: '14.7.1',
          build: '18G82',
          kernel_version:
            'Darwin Kernel Version 20.6.0: Mon Jun 21 21:23:35 PDT 2021; root:xnu-7195.140.42~10/RELEASE_ARM64_T8101',
          rooted: false,
          type: 'os',
        },
        trace: {
          trace_id: TRACE_ID,
          span_id: 'b0e6f15b45c36b12',
          op: 'ui.action.click',
          type: 'trace',
        },
        profile: {profiler_id: 'a0f6f14c42c36b13'},
      },
    }),
  };
};

const mockedTrace = (project: Project): TraceTree.EAPSpan =>
  makeEAPSpan({
    event_id: '8806ea4691c24fc7b1c77ecd78df574f',
    transaction: 'MainActivity.add_attachment',
    transaction_id: '8806ea4691c24fc7b1c77ecd78df574f',
    name: 'MainActivity.add_attachment',
    op: 'navigation',
    project_id: parseInt(project.id, 10),
    project_slug: project.slug,
    parent_span_id: null,
    is_transaction: true,
    start_timestamp: 1678290374.150561,
    end_timestamp: 1678290375.150561,
    errors: [
      makeEAPError({
        event_id: 'c6971a73454646338bc3ec80c70f8891',
        issue_id: 104,
        project_id: parseInt(project.id, 10),
        project_slug: project.slug,
        description: 'ApplicationNotResponding: ANR for at least 5000 ms.',
        level: 'error',
        start_timestamp: 1678290374.150561,
        transaction: 'MainActivity.add_attachment',
      }),
    ],
    occurrences: [
      makeEAPOccurrence({
        event_id: '8806ea4691c24fc7b1c77ecd78df574f',
        issue_id: 110,
        short_id: 'SENTRY-ANDROID-1R',
        project_id: parseInt(project.id, 10),
        project_slug: project.slug,
        description: 'File IO on Main Thread',
        level: 'info',
        culprit: 'MainActivity.add_attachment',
        issue_type: 1008,
        start_timestamp: 1678290374.150562,
        transaction: 'MainActivity.add_attachment',
      }),
    ],
  });

const mockGroupApis = (
  organization: Organization,
  project: Project,
  group: Group,
  event: Event,
  replayId?: string,
  trace?: TraceTree.EAPSpan
) => {
  MockApiClient.addMockResponse({
    url: `/organizations/${organization.slug}/issues/`,
    body: [],
  });
  MockApiClient.addMockResponse({
    url: '/organizations/org-slug/issues/1/events/',
    body: [],
  });
  MockApiClient.addMockResponse({
    url: '/organizations/org-slug/flags/logs/',
    body: {data: []},
  });
  MockApiClient.addMockResponse({
    url: `/organizations/${organization.slug}/issues/${group.id}/`,
    body: group,
  });

  MockApiClient.addMockResponse({
    url: `/organizations/${organization.slug}/issues/${group.id}/events/recommended/`,
    body: event,
  });

  MockApiClient.addMockResponse({
    url: `/organizations/${organization.slug}/replays/${replayId}/`,
    body: {},
  });

  MockApiClient.addMockResponse({
    url: `/projects/${organization.slug}/${project.slug}/issues/`,
    method: 'PUT',
  });

  MockApiClient.addMockResponse({
    url: `/organizations/${organization.slug}/issues/${group.id}/tags/`,
    body: [],
  });

  MockApiClient.addMockResponse({
    url: `/organizations/${organization.slug}/trace/${TRACE_ID}/`,
    body: trace ? ([trace] satisfies TraceTree.EAPTrace) : [],
  });

  MockApiClient.addMockResponse({
    url: `/organizations/${organization.slug}/issues/${group.id}/integrations/`,
    body: [],
  });

  MockApiClient.addMockResponse({
    url: `/organizations/${organization.slug}/issues/${group.id}/external-issues/`,
    body: [],
  });

  MockApiClient.addMockResponse({
    url: `/organizations/${organization.slug}/issues/${group.id}/current-release/`,
    body: {currentRelease: null},
  });

  MockApiClient.addMockResponse({
    url: `/organizations/${organization.slug}/prompts-activity/`,
    body: {data: {}, features: {issue_feedback_hidden: {}}},
  });

  MockApiClient.addMockResponse({
    url: `/organizations/${organization.slug}/prompts-activity/`,
    method: 'PUT',
  });

  MockApiClient.addMockResponse({
    url: `/projects/${organization.slug}/${project.slug}/events/${event.id}/grouping-info/`,
    body: {},
  });
  MockApiClient.addMockResponse({
    url: `/projects/${organization.slug}/${project.slug}/codeowners/`,
    body: [],
  });
  MockApiClient.addMockResponse({
    url: `/organizations/${organization.slug}/code-mappings/`,
    method: 'GET',
    body: [],
  });
  MockApiClient.addMockResponse({
    url: `/projects/${organization.slug}/${project.slug}/events/${event.id}/actionable-items/`,
    body: {errors: []},
  });

  // Sentry related mocks
  MockApiClient.addMockResponse({url: '/sentry-apps/', body: []});

  MockApiClient.addMockResponse({
    url: `/organizations/${organization.slug}/sentry-apps/`,
    body: [],
  });

  MockApiClient.addMockResponse({
    url: `/organizations/${organization.slug}/sentry-app-components/`,
    body: [],
    match: [MockApiClient.matchQuery({projectId: project.id})],
  });

  MockApiClient.addMockResponse({url: '/projects/org-slug/project-slug/', body: project});
  MockApiClient.addMockResponse({url: '/organizations/org-slug/users/', body: []});
  MockApiClient.addMockResponse({
    url: '/organizations/org-slug/projects/',
    body: [project],
  });

  MockApiClient.addMockResponse({url: '/customers/org-slug/policies/', body: {}});

  MockApiClient.addMockResponse({
    url: `/organizations/${organization.slug}/issues/${group.id}/first-last-release/`,
    method: 'GET',
  });
  MockApiClient.addMockResponse({
    url: `/organizations/${organization.slug}/events/`,
    body: {data: [], meta: {fields: {}, units: {}}},
  });
  MockApiClient.addMockResponse({
    url: `/projects/${organization.slug}/${project.slug}/`,
    body: project,
  });

  MockApiClient.addMockResponse({
    url: `/organizations/${organization.slug}/issues/${group.id}/autofix/setup/`,
    method: 'GET',
    body: AutofixSetupFixture({integration: {ok: true, reason: null}}),
  });
  MockApiClient.addMockResponse({
    url: `/organizations/${organization.slug}/issues/${group.id}/autofix/`,
    body: {steps: []},
  });

  MockApiClient.addMockResponse({url: '/customers/org-slug/', method: 'GET', body: {}});

  MockApiClient.addMockResponse({
    url: `/organizations/${organization.slug}/profiling/chunks/`,
    body: {chunk: {profiler_id: event.contexts?.profile?.profiler_id}},
  });
};

describe('groupEventDetails', () => {
  beforeEach(() => {
    MockApiClient.clearMockResponses();
  });

  afterEach(() => {
    MockApiClient.clearMockResponses();
  });

  it.each([EntryType.EXCEPTION, EntryType.STACKTRACE])(
    'renders native %s frames',
    async entryType => {
      const props = makeDefaultMockData();
      const stacktrace = {
        frames: [
          FrameFixture({
            platform: 'cocoa',
            function: 'causeCrash',
            rawFunction: null,
            module: null,
          }),
        ],
        framesOmitted: null,
        hasSystemFrames: false,
        registers: null,
      };
      props.event = EventFixture({
        platform: 'cocoa',
        projectID: props.project.id,
        entries:
          entryType === EntryType.STACKTRACE
            ? [{type: EntryType.STACKTRACE, data: stacktrace}]
            : [
                {
                  type: EntryType.EXCEPTION,
                  data: {
                    values: [
                      {
                        type: 'EXC_BAD_ACCESS',
                        value: 'invalid address',
                        module: null,
                        mechanism: null,
                        threadId: null,
                        rawStacktrace: null,
                        stacktrace,
                      },
                    ],
                  },
                },
              ],
      });
      ProjectsStore.loadInitialData([props.project]);
      mockGroupApis(props.organization, props.project, props.group, props.event);
      MockApiClient.addMockResponse({
        url: `/projects/${props.organization.slug}/${props.project.slug}/events/${props.event.id}/committers/`,
        body: {committers: []},
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/prompts-activity/',
        body: {dismissed_ts: undefined, snoozed_ts: undefined},
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/sentry-app-components/',
        body: [],
      });
      const stacktraceLinkMock = MockApiClient.addMockResponse({
        url: '/projects/org-slug/project-slug/stacktrace-link/',
        body: {config: null, sourceUrl: null, integrations: []},
      });
      render(<GroupEventDetailsWithProvider groupId={props.group.id} />, {
        organization: props.organization,
        initialRouterConfig: props.initialRouterConfig,
      });

      expect(await screen.findByText('causeCrash')).toBeInTheDocument();
      expect(screen.getByTestId('native-stack-trace-frame-title')).toBeInTheDocument();
      await waitFor(() => expect(stacktraceLinkMock).toHaveBeenCalled());
    }
  );

  describe('source-map issue content', () => {
    const eventUrl = '/organizations/org-slug/issues/1/events/recommended/';
    const diagnosticUrl =
      '/projects/org-slug/project-slug/events/sample-event/source-map-debug/';
    let props: ReturnType<typeof makeDefaultMockData>;

    beforeEach(() => {
      props = makeDefaultMockData();
      props.group = GroupFixture({
        issueCategory: IssueCategory.CONFIGURATION,
        issueType: IssueType.SOURCEMAP_CONFIGURATION,
      });
      props.event = EventFixture({
        sdk: {name: 'sentry.javascript.browser', version: '10.0.0'},
        occurrence: {
          ...EventFixture().occurrence!,
          evidenceData: {sampleEventId: 'sample-event'},
        },
      });
      mockGroupApis(props.organization, props.project, props.group, props.event);
      MockApiClient.addMockResponse({
        url: diagnosticUrl,
        body: SourceMapDebugResponseFixture(),
      });
    });

    it('loads project content before the sample, then shows the diagnosis and event header', async () => {
      const sampleResponse = Promise.withResolvers<void>();
      MockApiClient.addMockResponse({
        url: eventUrl,
        body: props.event,
        asyncDelay: sampleResponse.promise,
      });
      render(<GroupEventDetailsWithProvider groupId={props.group.id} />, {
        organization: props.organization,
        initialRouterConfig: props.initialRouterConfig,
      });

      expect(await screen.findByRole('heading', {name: 'Problem'})).toBeInTheDocument();
      expect(
        await screen.findByText('No impacted events found in the last 30 days.')
      ).toBeInTheDocument();

      await act(() => {
        sampleResponse.resolve();
        return sampleResponse.promise;
      });

      expect(
        await screen.findByRole('button', {name: 'Upload Instructions'})
      ).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Copy Event ID'})).toBeInTheDocument();
      expect(screen.getByRole('link', {name: 'JSON'})).toHaveAttribute(
        'href',
        `${props.organization.links.regionUrl}/api/0/projects/${props.organization.slug}/${props.project.slug}/events/${props.event.id}/json/`
      );
    });

    it.each([
      {
        url: eventUrl,
        statusCode: 404,
        message:
          'No sample event is available for diagnosis. Use the troubleshooting suggestions below.',
      },
      {
        url: eventUrl,
        statusCode: 500,
        message: 'Unable to load a sample event for diagnosis.',
      },
      {
        url: diagnosticUrl,
        statusCode: 404,
        message:
          'The sample event is no longer available for diagnosis. Use the troubleshooting suggestions below.',
      },
    ])(
      'keeps project content visible after $statusCode from $url',
      async ({url, statusCode, message}) => {
        MockApiClient.addMockResponse({url, statusCode});
        render(<GroupEventDetailsWithProvider groupId={props.group.id} />, {
          organization: props.organization,
          initialRouterConfig: props.initialRouterConfig,
        });

        expect(await screen.findByText(message)).toBeInTheDocument();
        expect(screen.getByRole('heading', {name: 'Problem'})).toBeInTheDocument();
        expect(screen.getByRole('heading', {name: 'Impact'})).toBeInTheDocument();
      }
    );

    it.each([eventUrl, diagnosticUrl])(
      'keeps the cached diagnosis after a failed refresh of %s',
      async url => {
        const queryClient = makeTestQueryClient();
        await queryClient.fetchQuery(
          groupEventApiOptions({
            orgSlug: props.organization.slug,
            groupId: props.group.id,
            eventId: 'recommended',
            environments: [],
          })
        );
        await queryClient.fetchQuery(
          apiOptions.as<SourceMapDebugResponse>()(
            '/projects/$organizationIdOrSlug/$projectIdOrSlug/events/$eventId/source-map-debug/',
            {
              path: {
                organizationIdOrSlug: props.organization.slug,
                projectIdOrSlug: props.project.slug,
                eventId: 'sample-event',
              },
              staleTime: Infinity,
            }
          )
        );
        MockApiClient.addMockResponse({url, statusCode: 500});
        await queryClient.refetchQueries();

        render(
          <QueryClientProvider client={queryClient}>
            <GroupEventDetailsWithProvider groupId={props.group.id} />
          </QueryClientProvider>,
          {
            organization: props.organization,
            initialRouterConfig: props.initialRouterConfig,
          }
        );

        expect(
          await screen.findByRole('button', {name: 'Upload Instructions'})
        ).toBeInTheDocument();
      }
    );

    it('retries the sample request and displays its diagnosis', async () => {
      MockApiClient.addMockResponse({url: eventUrl, statusCode: 500});
      render(<GroupEventDetailsWithProvider groupId={props.group.id} />, {
        organization: props.organization,
        initialRouterConfig: props.initialRouterConfig,
      });
      const retry = await screen.findByRole('button', {name: 'Retry'});

      MockApiClient.addMockResponse({url: eventUrl, body: props.event});
      await userEvent.click(retry);

      expect(
        await screen.findByRole('button', {name: 'Upload Instructions'})
      ).toBeInTheDocument();
    });

    it('shows general guidance when the sample has no SDK', async () => {
      MockApiClient.addMockResponse({
        url: eventUrl,
        body: EventFixture({...props.event, sdk: undefined}),
      });
      render(<GroupEventDetailsWithProvider groupId={props.group.id} />, {
        organization: props.organization,
        initialRouterConfig: props.initialRouterConfig,
      });

      expect(
        await screen.findByText(
          'Diagnostic information is unavailable for this sample. Use the troubleshooting suggestions below.'
        )
      ).toBeInTheDocument();
      expect(
        screen.getByRole('button', {name: 'Verify Artifacts Are Uploaded'})
      ).toBeInTheDocument();
    });
  });

  it('redirects on switching to an invalid environment selection for event', async () => {
    const props = makeDefaultMockData();
    const eventRouterConfig = {
      ...props.initialRouterConfig,
      location: {
        ...props.initialRouterConfig.location,
        pathname: `/organizations/${props.organization.slug}/issues/${props.group.id}/events/${props.event.id}/`,
      },
      route: '/organizations/:orgId/issues/:groupId/events/:eventId/',
    };
    mockGroupApis(props.organization, props.project, props.group, props.event);

    MockApiClient.addMockResponse({
      url: `/organizations/${props.organization.slug}/issues/${props.group.id}/events/${props.event.id}/`,
      body: props.event,
    });

    const {router} = render(<GroupEventDetailsWithProvider groupId={props.group.id} />, {
      organization: props.organization,
      initialRouterConfig: eventRouterConfig,
    });
    expect(
      await screen.findByRole('button', {name: 'Copy Event ID'})
    ).toBeInTheDocument();

    router.navigate(`${router.location.pathname}?environment=prod`);

    await waitFor(() => {
      expect(router.location).toEqual(
        expect.objectContaining({
          pathname: `/organizations/${props.organization.slug}/issues/${props.group.id}/`,
          query: expect.objectContaining({environment: 'prod'}),
        })
      );
    });
  });

  it('does not redirect when switching to a valid environment selection for event', async () => {
    const props = makeDefaultMockData();
    mockGroupApis(props.organization, props.project, props.group, props.event);

    const {router} = render(<GroupEventDetailsWithProvider groupId={props.group.id} />, {
      organization: props.organization,
      initialRouterConfig: props.initialRouterConfig,
    });

    const initialPathname = router.location.pathname;
    router.navigate(`${initialPathname}?environment=`);

    expect(await screen.findByTestId('group-event-details')).toBeInTheDocument();

    // Should not redirect - pathname should remain the same
    expect(router.location).toEqual(
      expect.objectContaining({
        pathname: initialPathname,
        query: expect.objectContaining({environment: ''}),
      })
    );
  });

  it('retries a failed event request without clearing filters', async () => {
    const props = makeDefaultMockData();

    mockGroupApis(props.organization, props.project, props.group, props.event);

    const url = `/organizations/${props.organization.slug}/issues/${props.group.id}/events/recommended/`;
    MockApiClient.addMockResponse({url, statusCode: 500});

    const query = {query: 'release:1.0', environment: 'dev', statsPeriod: '7d'};

    render(<GroupEventDetailsWithProvider groupId={props.group.id} />, {
      organization: props.organization,
      initialRouterConfig: {
        ...props.initialRouterConfig,
        location: {
          pathname: `/organizations/${props.organization.slug}/issues/${props.group.id}/`,
          query,
        },
      },
    });

    const retryButton = await screen.findByRole('button', {name: 'Retry'});
    expect(
      screen.getByText('The server encountered an error while processing this request.')
    ).toBeInTheDocument();
    expect(screen.queryByText(/couldn't track down an event/)).not.toBeInTheDocument();

    const retryRequest = MockApiClient.addMockResponse({url, body: props.event});
    await userEvent.click(retryButton);

    expect(
      await screen.findByRole('button', {name: 'Copy Event ID'})
    ).toBeInTheDocument();
    expect(retryRequest).toHaveBeenCalledWith(
      url,
      expect.objectContaining({
        query: expect.objectContaining({...query, environment: ['dev']}),
      })
    );
  });

  it.each([
    {statusCode: 503, buttonName: 'Copy Event ID'},
    {statusCode: 403, buttonName: 'Retry'},
  ])(
    'handles a $statusCode refresh failure with cached event data',
    async ({statusCode, buttonName}) => {
      const props = makeDefaultMockData();
      mockGroupApis(props.organization, props.project, props.group, props.event);
      const queryClient = makeTestQueryClient();
      const eventOptions = {
        ...groupEventApiOptions({
          orgSlug: props.organization.slug,
          groupId: props.group.id,
          eventId: 'recommended',
          environments: [],
        }),
        staleTime: 0,
      };
      await queryClient.fetchQuery(eventOptions);
      MockApiClient.addMockResponse({
        url: `/organizations/${props.organization.slug}/issues/${props.group.id}/events/recommended/`,
        statusCode,
      });
      await expect(queryClient.fetchQuery(eventOptions)).rejects.toMatchObject({
        status: statusCode,
      });

      render(
        <QueryClientProvider client={queryClient}>
          <GroupEventDetailsWithProvider groupId={props.group.id} />
        </QueryClientProvider>,
        {organization: props.organization, initialRouterConfig: props.initialRouterConfig}
      );

      expect(await screen.findByRole('button', {name: buttonName})).toBeInTheDocument();
    }
  );

  it.each([
    {statusCode: 400, detail: 'Invalid search query.', message: 'Invalid search query.'},
    {
      statusCode: 403,
      detail: undefined,
      message: 'You do not have permission to load this data.',
    },
  ])(
    'explains event request errors with status $statusCode',
    async ({statusCode, detail, message}) => {
      const props = makeDefaultMockData();
      mockGroupApis(props.organization, props.project, props.group, props.event);
      MockApiClient.addMockResponse({
        url: `/organizations/${props.organization.slug}/issues/${props.group.id}/events/recommended/`,
        statusCode,
        body: {detail},
      });

      render(<GroupEventDetailsWithProvider groupId={props.group.id} />, {
        organization: props.organization,
        initialRouterConfig: props.initialRouterConfig,
      });

      expect(await screen.findByText(message)).toBeInTheDocument();
      expect(
        screen.queryByRole('link', {name: 'Clear event filters'})
      ).not.toBeInTheDocument();
    }
  );

  it.each([
    {eventId: 'recommended', linkName: 'Clear event filters'},
    {eventId: 'missing-event', linkName: 'View recommended event'},
  ])(
    'preserves missing-event guidance for a 404 on $eventId',
    async ({eventId, linkName}) => {
      const props = makeDefaultMockData();
      mockGroupApis(props.organization, props.project, props.group, props.event);
      MockApiClient.addMockResponse({
        url: `/organizations/${props.organization.slug}/issues/${props.group.id}/events/${eventId}/`,
        statusCode: 404,
      });

      render(<GroupEventDetailsWithProvider groupId={props.group.id} />, {
        organization: props.organization,
        initialRouterConfig: {
          location: {
            pathname: `/organizations/${props.organization.slug}/issues/${props.group.id}/events/${eventId}/`,
          },
          route: '/organizations/:orgId/issues/:groupId/events/:eventId/',
        },
      });

      expect(await screen.findByRole('link', {name: linkName})).toBeInTheDocument();
      expect(screen.queryByRole('button', {name: 'Retry'})).not.toBeInTheDocument();
    }
  );

  it('preserves reprocessing progress when an event request fails', async () => {
    const props = makeDefaultMockData();
    const group = GroupFixture({
      status: GroupStatus.REPROCESSING,
      statusDetails: {pendingEvents: 5, info: null},
      activity: [
        {
          id: 'reprocess-activity',
          dateCreated: '2026-01-01T00:00:00Z',
          type: GroupActivityType.REPROCESS,
          data: {eventCount: 10, newGroupId: 2, oldGroupId: 1},
        },
      ],
    });
    mockGroupApis(props.organization, props.project, group, props.event);
    MockApiClient.addMockResponse({
      url: `/organizations/${props.organization.slug}/issues/${group.id}/events/recommended/`,
      statusCode: 500,
    });

    render(<GroupEventDetailsWithProvider groupId={props.group.id} />, {
      organization: props.organization,
      initialRouterConfig: props.initialRouterConfig,
    });

    expect(
      await screen.findByRole('heading', {name: 'Reprocessing…'})
    ).toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'Retry'})).not.toBeInTheDocument();
  });

  it('renders the Span Evidence section for Performance Issues', async () => {
    const props = makeDefaultMockData();
    const group = GroupFixture({
      issueCategory: IssueCategory.PERFORMANCE,
      issueType: IssueType.PERFORMANCE_N_PLUS_ONE_DB_QUERIES,
    });
    const transactionEvent = EventFixture({
      entries: [{type: EntryType.SPANS, data: []}],
      contexts: {trace: {trace_id: TRACE_ID, span_id: 'b0e6f15b45c36b12', type: 'trace'}},
    });

    mockGroupApis(props.organization, props.project, group, transactionEvent);

    render(<GroupEventDetailsWithProvider groupId={props.group.id} />, {
      organization: props.organization,
      initialRouterConfig: props.initialRouterConfig,
    });

    expect(
      await screen.findByRole('region', {name: 'Span Evidence'})
    ).toBeInTheDocument();
    expect(
      screen.getByRole('button', {name: 'Collapse Span Evidence Section'})
    ).toBeInTheDocument();
  });

  it('renders the Function Evidence section for Profile Issues', async () => {
    const props = makeDefaultMockData();
    const group = GroupFixture({
      issueCategory: IssueCategory.PERFORMANCE,
      issueType: IssueType.PROFILE_FILE_IO_MAIN_THREAD,
    });
    const transactionEvent = EventFixture({
      entries: [],
      occurrence: {
        evidenceDisplay: [],
        evidenceData: {templateName: 'profile'},
        type: 2001,
      },
    });

    mockGroupApis(props.organization, props.project, group, transactionEvent);

    render(<GroupEventDetailsWithProvider groupId={props.group.id} />, {
      organization: props.organization,
      initialRouterConfig: props.initialRouterConfig,
    });

    expect(
      await screen.findByRole('region', {name: 'Function Evidence'})
    ).toBeInTheDocument();
    expect(
      screen.getByRole('button', {name: 'Collapse Function Evidence Section'})
    ).toBeInTheDocument();
  });

  it('renders event tags ui', async () => {
    const {organization, project, group, event, initialRouterConfig} =
      makeDefaultMockData();
    mockGroupApis(organization, project, group, event);
    render(<GroupEventDetailsWithProvider groupId={group.id} />, {
      organization,
      initialRouterConfig,
    });

    expect(await screen.findByRole('region', {name: 'Tags'})).toBeInTheDocument();
    const highlights = screen.getByRole('region', {name: 'Highlights'});

    expect(within(highlights).getByRole('button', {name: 'Edit'})).toBeInTheDocument();
    // No highlights setup
    expect(
      await within(highlights).findByRole('button', {name: 'Add Highlights'})
    ).toBeInTheDocument();
    expect(screen.getByText("There's nothing here...")).toBeInTheDocument();
  });

  it('renders tags but no highlights for session health issues', async () => {
    const props = makeDefaultMockData();
    const group = GroupFixture({
      issueCategory: IssueCategory.METRIC,
      issueType: IssueType.SESSION_HEALTH,
    });
    mockGroupApis(props.organization, props.project, group, props.event);
    render(<GroupEventDetailsWithProvider groupId={group.id} />, {
      organization: props.organization,
      initialRouterConfig: props.initialRouterConfig,
    });

    expect(await screen.findByRole('region', {name: 'Tags'})).toBeInTheDocument();
    expect(screen.queryByRole('region', {name: 'Highlights'})).not.toBeInTheDocument();
  });

  describe('ANR Root Cause', () => {
    beforeEach(() => {
      MockApiClient.clearMockResponses();
    });
    it('shows anr root cause', async () => {
      const props = makeDefaultMockData();
      mockGroupApis(
        props.organization,
        props.project,
        props.group,
        props.event,
        undefined,
        mockedTrace(props.project)
      );

      render(<GroupEventDetailsWithProvider groupId={props.group.id} />, {
        organization: props.organization,
        initialRouterConfig: props.initialRouterConfig,
      });

      expect(
        await screen.findByRole('region', {name: 'Suspect Root Cause'})
      ).toBeInTheDocument();
      expect(
        screen.getByRole('button', {name: 'Collapse Suspect Root Cause Section'})
      ).toBeInTheDocument();
      expect(screen.getByText('File IO on Main Thread')).toBeInTheDocument();
    });

    it('shows anr root cause for non-fatal ANR events', async () => {
      const props = makeDefaultMockData();
      const event = {
        ...props.event,
        tags: [
          {key: 'environment', value: 'dev'},
          {key: 'mechanism', value: 'NonFatalANR'},
        ],
      };
      mockGroupApis(
        props.organization,
        props.project,
        props.group,
        event,
        undefined,
        mockedTrace(props.project)
      );

      render(<GroupEventDetailsWithProvider groupId={props.group.id} />, {
        organization: props.organization,
        initialRouterConfig: props.initialRouterConfig,
      });

      expect(
        await screen.findByRole('region', {name: 'Suspect Root Cause'})
      ).toBeInTheDocument();
      expect(screen.getByText('File IO on Main Thread')).toBeInTheDocument();
    });

    it('shows ANR profile section for Android ANR events', async () => {
      const project = ProjectFixture({platform: 'android'});
      const props = makeDefaultMockData(undefined, project);
      ProjectsStore.loadInitialData([props.project]);
      mockGroupApis(
        props.organization,
        props.project,
        props.group,
        props.event,
        undefined,
        mockedTrace(props.project)
      );

      render(<GroupEventDetailsWithProvider groupId={props.group.id} />, {
        organization: props.organization,
        initialRouterConfig: props.initialRouterConfig,
      });

      expect(
        await screen.findByRole('region', {name: 'profile-preview'})
      ).toBeInTheDocument();
      expect(screen.getByText('ANR Profile')).toBeInTheDocument();
    });

    it('renders App Hang profile section for iOS ANR events', async () => {
      const project = ProjectFixture({platform: 'apple-ios'});
      const props = makeDefaultMockData(undefined, project);
      ProjectsStore.loadInitialData([props.project]);

      mockGroupApis(
        props.organization,
        props.project,
        props.group,
        props.event,
        undefined,
        mockedTrace(props.project)
      );

      render(<GroupEventDetailsWithProvider groupId={props.group.id} />, {
        organization: props.organization,
        initialRouterConfig: props.initialRouterConfig,
      });

      expect(
        await screen.findByRole('region', {name: 'profile-preview'})
      ).toBeInTheDocument();
      expect(screen.getByText('App Hang Profile')).toBeInTheDocument();
    });

    it('does not render ANR profile section for js events', async () => {
      const project = ProjectFixture({platform: 'javascript-electron'});
      const props = makeDefaultMockData(undefined, project);
      ProjectsStore.loadInitialData([props.project]);

      mockGroupApis(
        props.organization,
        props.project,
        props.group,
        props.event,
        undefined,
        mockedTrace(props.project)
      );

      render(<GroupEventDetailsWithProvider groupId={props.group.id} />, {
        organization: props.organization,
        initialRouterConfig: props.initialRouterConfig,
      });

      // Wait for component to render by checking for an element that should be present
      expect(await screen.findByTestId('group-event-details')).toBeInTheDocument();

      // Check that profile-preview does not exist
      expect(
        screen.queryByRole('region', {name: 'profile-preview'})
      ).not.toBeInTheDocument();
    });

    it('does not render root cause section if related perf issues do not exist', async () => {
      const props = makeDefaultMockData();
      const trace = mockedTrace(props.project);
      mockGroupApis(
        props.organization,
        props.project,
        props.group,
        props.event,
        undefined,
        {...trace, occurrences: []}
      );

      render(<GroupEventDetailsWithProvider groupId={props.group.id} />, {
        organization: props.organization,
        initialRouterConfig: props.initialRouterConfig,
      });

      // mechanism: ANR
      expect(await screen.findByText('ANR')).toBeInTheDocument();
      expect(
        screen.queryByRole('region', {name: 'Suspect Root Cause'})
      ).not.toBeInTheDocument();
      expect(screen.queryByText('File IO on Main Thread')).not.toBeInTheDocument();
    });
  });
});
