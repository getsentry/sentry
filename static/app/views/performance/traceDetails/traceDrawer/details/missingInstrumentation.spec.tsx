import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';

import {act, render, screen} from 'sentry-test/reactTestingLibrary';

import {ProjectsStore} from 'sentry/stores/projectsStore';
import type {Organization} from 'sentry/types/organization';
import type {TraceTree} from 'sentry/views/performance/traceDetails/traceModels/traceTree';
import type {TraceTreeNodeExtra} from 'sentry/views/performance/traceDetails/traceModels/traceTreeNode/baseNode';
import {EapSpanNode} from 'sentry/views/performance/traceDetails/traceModels/traceTreeNode/eapSpanNode';
import {NoInstrumentationNode} from 'sentry/views/performance/traceDetails/traceModels/traceTreeNode/noInstrumentationNode';
import {makeEAPSpan} from 'sentry/views/performance/traceDetails/traceModels/traceTreeTestUtils';
import {DEFAULT_TRACE_VIEW_PREFERENCES} from 'sentry/views/performance/traceDetails/traceState/tracePreferences';
import {TraceStateProvider} from 'sentry/views/performance/traceDetails/traceState/traceStateProvider';

import {MissingInstrumentationNodeDetails} from './missingInstrumentation';

const createMockExtra = (
  overrides: Partial<TraceTreeNodeExtra> = {}
): TraceTreeNodeExtra => ({organization: OrganizationFixture(), ...overrides});

describe('MissingInstrumentationNodeDetails', () => {
  beforeEach(() => {
    MockApiClient.clearMockResponses();
  });

  it('renders missing instrumentation details with title and subtitle', () => {
    const organization = OrganizationFixture();
    const project = ProjectFixture({id: '1', slug: 'project_slug'});

    act(() => ProjectsStore.loadInitialData([project]));

    const extra = createMockExtra({organization});

    // Create previous and next span nodes
    const previousSpanValue = makeEAPSpan({
      event_id: 'previous-span-id',
      op: 'db.query',
      description: 'SELECT * FROM users',
      start_timestamp: 1000,
      end_timestamp: 1001,
    });
    const previousNode = new EapSpanNode(null, previousSpanValue, extra);

    const nextSpanValue = makeEAPSpan({
      event_id: 'next-span-id',
      op: 'http.client',
      description: 'GET /api/data',
      start_timestamp: 1002,
      end_timestamp: 1003,
    });
    const nextNode = new EapSpanNode(null, nextSpanValue, extra);

    // Create the missing instrumentation span value
    const missingInstrumentationValue = {
      type: 'missing_instrumentation' as const,
      start_timestamp: 1001,
      timestamp: 1002,
    };

    const node = new NoInstrumentationNode(
      previousNode,
      nextNode,
      null,
      missingInstrumentationValue,
      extra
    );

    render(
      <TraceStateProvider initialPreferences={DEFAULT_TRACE_VIEW_PREFERENCES}>
        <MissingInstrumentationNodeDetails
          node={node}
          organization={organization}
          onTabScrollToNode={jest.fn()}
          traceId="test-trace-id"
          tree={null as any}
        />
      </TraceStateProvider>
    );

    expect(screen.getByText('No Instrumentation')).toBeInTheDocument();

    expect(screen.getByText('How Awkward')).toBeInTheDocument();

    expect(
      screen.getByText(/It looks like there's more than 100ms unaccounted for/)
    ).toBeInTheDocument();

    expect(
      screen.getByText(
        "If you'd prefer, you can also turn the feature off in the settings above."
      )
    ).toBeInTheDocument();
  });

  it('links to the parent transaction profile when the transaction has a profiler id', async () => {
    const organization = OrganizationFixture();
    const chunkRequest = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/profiling/chunks/`,
      body: {chunk: null},
    });

    renderGapInTransaction(organization, {
      profiler_id: 'profiler-id',
      transaction_id: 'transaction-event-id',
      additional_attributes: {'thread.id': '123'},
    });

    const link = await screen.findByRole('button', {name: 'Open in Profiling'});

    expect(chunkRequest).toHaveBeenCalledWith(
      expect.anything(),
      expect.objectContaining({
        query: expect.objectContaining({profiler_id: 'profiler-id'}),
      })
    );
    expect(link).toHaveAttribute(
      'href',
      expect.stringContaining('profilerId=profiler-id')
    );
    expect(link).toHaveAttribute('href', expect.stringContaining('tid=123'));
    expect(link).toHaveAttribute(
      'href',
      expect.stringContaining('eventId=transaction-event-id')
    );
  });

  it('links to the parent transaction profile when the transaction has a profile id', async () => {
    const organization = OrganizationFixture();
    const profileRequest = MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/project_slug/profiling/profiles/profile-id/`,
      statusCode: 404,
    });

    renderGapInTransaction(organization, {profile_id: 'profile-id'});

    const link = await screen.findByRole('button', {name: 'Open in Profiling'});

    expect(profileRequest).toHaveBeenCalled();
    expect(link).toHaveAttribute(
      'href',
      expect.stringContaining(
        `/organizations/${organization.slug}/explore/profiles/profile/project_slug/profile-id/flamegraph/`
      )
    );
  });

  it('shows profiling setup when the parent transaction has no profile', () => {
    renderGapInTransaction(OrganizationFixture(), {});

    expect(screen.getByText('Profiling for a Better Picture')).toBeInTheDocument();
    expect(
      screen.queryByRole('button', {name: 'Open in Profiling'})
    ).not.toBeInTheDocument();
  });
});

function renderGapInTransaction(
  organization: Organization,
  transactionOverrides: Partial<TraceTree.EAPSpan>
) {
  const project = ProjectFixture({
    id: '1',
    slug: 'project_slug',
    platform: 'python',
    hasProfiles: false,
  });

  act(() => ProjectsStore.loadInitialData([project]));

  const extra = createMockExtra({organization});

  const transactionNode = new EapSpanNode(
    null,
    makeEAPSpan({
      event_id: 'transaction-span-id',
      is_transaction: true,
      start_timestamp: 1000,
      end_timestamp: 1004,
      ...transactionOverrides,
    }),
    extra
  );
  const previousNode = new EapSpanNode(
    transactionNode,
    makeEAPSpan({
      event_id: 'previous-span-id',
      start_timestamp: 1000,
      end_timestamp: 1001,
    }),
    extra
  );
  const nextNode = new EapSpanNode(
    transactionNode,
    makeEAPSpan({event_id: 'next-span-id', start_timestamp: 1002, end_timestamp: 1003}),
    extra
  );
  const node = new NoInstrumentationNode(
    previousNode,
    nextNode,
    transactionNode,
    {type: 'missing_instrumentation', start_timestamp: 1001, timestamp: 1002},
    extra
  );

  render(
    <TraceStateProvider initialPreferences={DEFAULT_TRACE_VIEW_PREFERENCES}>
      <MissingInstrumentationNodeDetails
        node={node}
        organization={organization}
        onTabScrollToNode={jest.fn()}
        traceId="test-trace-id"
        tree={null as any}
      />
    </TraceStateProvider>
  );
}
