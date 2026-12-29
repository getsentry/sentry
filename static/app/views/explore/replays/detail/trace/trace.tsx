import {useMemo} from 'react';
import styled from '@emotion/styled';
import {IconSad} from '@sentry/icons/sad';

import {Stack} from '@sentry/scraps/layout';

import {LoadingIndicator as Loading} from 'sentry/components/loadingIndicator';
import {Placeholder} from 'sentry/components/placeholder';
import {StyledEmptyStateWarning as EmptyState} from 'sentry/components/replays/layout/emptyState';
import {FluidHeight} from 'sentry/components/replays/layout/fluidHeight';
import {t} from 'sentry/locale';
import type {HydratedReplayRecord} from 'sentry/types/replay';
import {useRouteAnalyticsParams} from 'sentry/utils/routeAnalytics/useRouteAnalyticsParams';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useProjects} from 'sentry/utils/useProjects';
import {useReplayTraceMeta} from 'sentry/views/performance/traceDetails/traceApi/useReplayTraceMeta';
import {useTrace} from 'sentry/views/performance/traceDetails/traceApi/useTrace';
import {useTraceRootEvent} from 'sentry/views/performance/traceDetails/traceApi/useTraceRootEvent';
import {useTraceTree} from 'sentry/views/performance/traceDetails/traceApi/useTraceTree';
import {useTraceWebVitalMetrics} from 'sentry/views/performance/traceDetails/traceApi/useTraceWebVitalMetrics';
import type {TracePreferencesState} from 'sentry/views/performance/traceDetails/traceState/tracePreferences';
import {getInitialTracePreferences} from 'sentry/views/performance/traceDetails/traceState/tracePreferences';
import {TraceStateProvider} from 'sentry/views/performance/traceDetails/traceState/traceStateProvider';
import {TraceWaterfall} from 'sentry/views/performance/traceDetails/traceWaterfall';
import {useTraceStateAnalytics} from 'sentry/views/performance/traceDetails/useTraceStateAnalytics';

import {useReplayTraces} from './useReplayTraces';

function TracesNotFound({performanceActive}: {performanceActive: boolean}) {
  // We want to send the 'trace_status' data if the project actively uses and has access to the performance monitoring.
  useRouteAnalyticsParams(performanceActive ? {trace_status: 'trace missing'} : {});

  return (
    <BorderedSection data-test-id="replay-details-trace-tab">
      <EmptyState data-test-id="empty-state">
        <p>{t('No traces found')}</p>
      </EmptyState>
    </BorderedSection>
  );
}

const DEFAULT_REPLAY_TRACE_VIEW_PREFERENCES: TracePreferencesState = {
  drawer: {
    minimized: false,
    sizes: {'drawer left': 0.33, 'drawer right': 0.33, 'drawer bottom': 0.4},
    layoutOptions: [],
  },
  missing_instrumentation: true,
  autogroup: {parent: true, sibling: true},
  compressed_timeline: false,
  clock_drift_correction: false,
  layout: 'drawer bottom',
  list: {width: 0.5},
};

const REPLAY_TRACE_WATERFALL_PREFERENCES_KEY = 'replay-trace-waterfall-preferences';

const REPLAY_TRACE_ADDITIONAL_ATTRIBUTES = [
  'thread.id',
  'http.response.status_code',
  'span.status',
];

export function NewTraceView({replay}: {replay: undefined | HydratedReplayRecord}) {
  const preferences = useMemo(
    () =>
      getInitialTracePreferences(
        REPLAY_TRACE_WATERFALL_PREFERENCES_KEY,
        DEFAULT_REPLAY_TRACE_VIEW_PREFERENCES,
        'replay'
      ),
    []
  );

  return (
    <TraceStateProvider
      initialPreferences={preferences}
      preferencesStorageKey={REPLAY_TRACE_WATERFALL_PREFERENCES_KEY}
    >
      <NewTraceViewImpl replay={replay} />
    </TraceStateProvider>
  );
}

function NewTraceViewImpl({replay}: {replay: undefined | HydratedReplayRecord}) {
  const organization = useOrganization();
  const {projects} = useProjects();
  const {eventView, indexComplete, indexError, replayTraces} = useReplayTraces({
    replayRecord: replay,
  });

  const firstTrace = replayTraces?.[0];
  const trace = useTrace({
    traceSlug: firstTrace?.traceSlug,
    timestamp: firstTrace?.timestamp,
    additionalAttributes: REPLAY_TRACE_ADDITIONAL_ATTRIBUTES,
  });
  const meta = useReplayTraceMeta(replay);
  const webVitalMetrics = useTraceWebVitalMetrics({
    enabled:
      !!firstTrace &&
      organization.features.includes('dashboards-web-vitals-trace-metrics'),
    queryParams: {
      start: undefined,
      end: undefined,
      statsPeriod: undefined,
      timestamp: firstTrace?.timestamp,
    },
    traceSlug: firstTrace?.traceSlug ?? '',
  });
  const tree = useTraceTree({
    trace,
    traceSlug: firstTrace?.traceSlug,
    replay: replay ?? null,
    webVitalMetrics,
  });

  useTraceStateAnalytics({
    trace,
    meta,
    organization,
    traceTreeSource: 'replay_details',
    tree,
  });

  const rootEvent = useTraceRootEvent({
    tree,
    logs: undefined,
    timestamp: firstTrace?.timestamp,
    traceId: firstTrace?.traceSlug ?? '',
  });

  const otherReplayTraces = useMemo(() => {
    if (!replayTraces) {
      return [];
    }
    return replayTraces.slice(1);
  }, [replayTraces]);

  if (indexError) {
    // Same style as <EmptyStateWarning>
    return (
      <BorderedSection>
        <EmptyState withIcon={false}>
          <IconSad legacySize="54px" />
          <p>{t('Unable to retrieve traces')}</p>
        </EmptyState>
      </BorderedSection>
    );
  }

  if (!replay || !indexComplete || !replayTraces || !eventView) {
    // Show the blank screen until we start fetching, thats when you get a spinner
    return (
      <StyledPlaceholder height="100%">
        {indexComplete ? null : <Loading />}
      </StyledPlaceholder>
    );
  }

  const project = projects.find(p => p.id === replay.project_id);
  const hasPerformance = project?.firstTransactionEvent === true;
  const performanceActive = hasPerformance;

  if (!firstTrace) {
    return <TracesNotFound performanceActive={performanceActive} />;
  }

  return (
    <Stack height="100%">
      <TraceWaterfall
        traceSlug={firstTrace.traceSlug}
        trace={trace}
        tree={tree}
        rootEventResults={rootEvent}
        replayTraces={otherReplayTraces}
        organization={organization}
        traceEventView={eventView}
        meta={meta}
        source="replay"
        replay={replay}
      />
    </Stack>
  );
}

// This has the gray background, to match other loaders on Replay Details
const StyledPlaceholder = styled(Placeholder)`
  border: 1px solid ${p => p.theme.tokens.border.primary};
  border-radius: ${p => p.theme.radius.md};
`;

// White background, to match the loaded component
const BorderedSection = styled(FluidHeight)`
  border: 1px solid ${p => p.theme.tokens.border.primary};
  border-radius: ${p => p.theme.radius.md};
`;
