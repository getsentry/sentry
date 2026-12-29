import {uuid4} from '@sentry/core';
import * as Sentry from '@sentry/react';

import {initializeOrg} from 'sentry-test/initializeOrg';
import {act, render, screen, waitFor, within} from 'sentry-test/reactTestingLibrary';

import {ProjectsStore} from 'sentry/stores/projectsStore';
import type {Organization} from 'sentry/types/organization';
import {TopBar} from 'sentry/views/navigation/topBar';

import ContinuosProfileProvider from './continuousProfileProvider';
import {useProfileTransaction} from './profilesProvider';

function TransactionStatus() {
  const transaction = useProfileTransaction();
  return transaction.isEnabled && transaction.isPending ? 'Loading transaction' : 'Ready';
}

describe('ContinuousProfileProvider', () => {
  beforeEach(() => {
    MockApiClient.clearMockResponses();
  });
  it('fetches chunk', async () => {
    const {organization, project} = initializeOrg();
    ProjectsStore.loadInitialData([project]);

    const captureMessage = jest.spyOn(Sentry, 'captureMessage');
    const chunkRequest = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/profiling/chunks/`,
      body: {},
    });

    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/events/1/`,
      body: {},
    });

    render(<ContinuosProfileProvider />, {
      organization,
      initialRouterConfig: {
        route: '/explore/profiles/profile/:projectId/:eventId/',
        location: {
          pathname: `/explore/profiles/profile/${project.slug}/1/`,
          query: {
            start: new Date().toISOString(),
            end: new Date().toISOString(),
            profilerId: uuid4(),
            eventId: '1',
          },
        },
      },
    });

    await waitFor(() => expect(chunkRequest).toHaveBeenCalled());
    expect(captureMessage).not.toHaveBeenCalled();
  });

  it('requires start, end and profilerId', async () => {
    for (const [start, end, profilerId] of [
      [undefined, new Date().toISOString(), uuid4()],
      [new Date().toISOString(), undefined, uuid4()],
      [new Date().toISOString(), new Date().toISOString(), undefined],
    ]) {
      const {organization, project} = initializeOrg();
      MockApiClient.addMockResponse({
        url: `/projects/${organization.slug}/${project.slug}/events/1/`,
        body: {},
      });
      const captureMessage = jest.spyOn(Sentry, 'captureMessage');
      render(<ContinuosProfileProvider />, {
        organization,
        initialRouterConfig: {
          route: '/explore/profiles/profile/:projectId/:eventId/',
          location: {
            pathname: `/explore/profiles/profile/${project.slug}/1/`,
            query: {
              start: start ?? '',
              end: end ?? '',
              profilerId: profilerId ?? '',
              eventId: '1',
            },
          },
        },
      });

      await waitFor(() =>
        expect(captureMessage).toHaveBeenCalledWith(
          expect.stringContaining(
            'Failed to fetch continuous profile - invalid chunk parameters.'
          )
        )
      );
    }
  });

  describe('when the URL has no transaction IDs', () => {
    const profilerId = 'a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6';
    const transactionSpanId = 'aaaaaaaaaaaaaaaa';
    const traceId = 'ff62a8b040f34bd7b3ac7f5c6d4d4d4d';

    function queryIncludes(text: string) {
      return (_url: string, options: {query?: Record<string, unknown>}) => {
        const query = options.query?.query;
        return typeof query === 'string' && query.includes(text);
      };
    }

    function mockRequests(
      organization: Organization,
      candidates: unknown[],
      lookupDelay?: Promise<void>
    ) {
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/profiling/chunks/`,
        body: {chunk: {}},
      });
      const lookupRequest = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/events/`,
        body: {data: candidates},
        match: [queryIncludes(`profiler.id:${profilerId}`)],
        asyncDelay: lookupDelay,
      });
      const transactionRequest = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/events/`,
        body: {
          data: [
            {
              is_transaction: true,
              span_id: transactionSpanId,
              trace: traceId,
              'span.description': '/dashboard/',
              'precise.start_ts': 1699999998,
              'precise.finish_ts': 1699999999,
            },
          ],
        },
        match: [queryIncludes(`transaction.span_id:${transactionSpanId}`)],
      });
      return {lookupRequest, transactionRequest};
    }

    const initialRouterConfig = (projectSlug: string) => ({
      route: '/explore/profiles/profile/:projectId/flamegraph/',
      location: {
        pathname: `/explore/profiles/profile/${projectSlug}/flamegraph/`,
        query: {
          start: '2023-11-14T22:13:18.000Z',
          end: '2023-11-14T22:13:19.000Z',
          profilerId,
        },
      },
    });

    it('shows the transaction when the profiler recorded one transaction in the window', async () => {
      const {organization, project} = initializeOrg();
      ProjectsStore.loadInitialData([project]);
      mockRequests(organization, [
        {'transaction.span_id': transactionSpanId, trace: traceId, 'count()': 3},
      ]);

      render(
        <TopBar.Slot.Provider>
          <TopBar />
          <ContinuosProfileProvider />
        </TopBar.Slot.Provider>,
        {organization, initialRouterConfig: initialRouterConfig(project.slug)}
      );

      const trail = within(screen.getByRole('banner')).getByRole('list');
      expect(
        await within(trail).findByRole('link', {name: '/dashboard/'})
      ).toBeInTheDocument();
    });

    it('shows no transaction when the profiler recorded several transactions in the window', async () => {
      const {organization, project} = initializeOrg();
      ProjectsStore.loadInitialData([project]);
      const {lookupRequest, transactionRequest} = mockRequests(organization, [
        {'transaction.span_id': transactionSpanId, trace: traceId, 'count()': 3},
        {'transaction.span_id': 'bbbbbbbbbbbbbbbb', trace: traceId, 'count()': 2},
      ]);

      render(
        <TopBar.Slot.Provider>
          <TopBar />
          <ContinuosProfileProvider />
        </TopBar.Slot.Provider>,
        {organization, initialRouterConfig: initialRouterConfig(project.slug)}
      );
      await waitFor(() => expect(lookupRequest).toHaveBeenCalled());
      await act(async () => {});

      expect(transactionRequest).not.toHaveBeenCalled();
    });

    it('reports the transaction as loading while the lookup is pending', async () => {
      const {organization, project} = initializeOrg();
      ProjectsStore.loadInitialData([project]);
      const lookup = Promise.withResolvers<void>();
      mockRequests(organization, [], lookup.promise);

      render(<ContinuosProfileProvider />, {
        organization,
        initialRouterConfig: {
          ...initialRouterConfig(project.slug),
          route: '/explore/profiles/profile/:projectId/',
          children: [{path: 'flamegraph/', element: <TransactionStatus />}],
        },
      });
      expect(await screen.findByText('Loading transaction')).toBeInTheDocument();
      lookup.resolve();

      expect(await screen.findByText('Ready')).toBeInTheDocument();
    });
  });

  it('does not look up the transaction when the URL has an event ID', async () => {
    const {organization, project} = initializeOrg();
    ProjectsStore.loadInitialData([project]);
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/profiling/chunks/`,
      body: {chunk: {}},
    });
    const eventsRequest = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/`,
      body: {data: []},
    });

    render(<ContinuosProfileProvider />, {
      organization,
      initialRouterConfig: {
        route: '/explore/profiles/profile/:projectId/flamegraph/',
        location: {
          pathname: `/explore/profiles/profile/${project.slug}/flamegraph/`,
          query: {
            start: '2023-11-14T22:13:18.000Z',
            end: '2023-11-14T22:13:19.000Z',
            profilerId: uuid4(),
            eventId: 'cccccccccccccccccccccccccccccccc',
          },
        },
      },
    });
    await waitFor(() => expect(eventsRequest).toHaveBeenCalled());

    expect(
      eventsRequest.mock.calls.map(([, options]) => String(options.query?.query))
    ).toEqual(['transaction.event_id:cccccccccccccccccccccccccccccccc']);
  });
});
