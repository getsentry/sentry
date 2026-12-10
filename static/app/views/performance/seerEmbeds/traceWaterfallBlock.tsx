import {useMemo} from 'react';
import {IconSpan} from '@sentry/icons/span';

import {Container} from '@sentry/scraps/layout';

import {SeerEmbedBlock} from 'sentry/components/seer/markdown/embeds/components/seerEmbedBlock';
import type {EmbedOutput} from 'sentry/components/seer/markdown/embeds/utils';
import {t} from 'sentry/locale';
import {getTimeStampFromTableDateField} from 'sentry/utils/dates';
import {getShortEventId} from 'sentry/utils/events';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useTrace} from 'sentry/views/performance/traceDetails/traceApi/useTrace';
import {useTraceMeta} from 'sentry/views/performance/traceDetails/traceApi/useTraceMeta';
import {useTraceRootEvent} from 'sentry/views/performance/traceDetails/traceApi/useTraceRootEvent';
import {useTraceTree} from 'sentry/views/performance/traceDetails/traceApi/useTraceTree';
import {useTraceWebVitalMetrics} from 'sentry/views/performance/traceDetails/traceApi/useTraceWebVitalMetrics';
import {
  DEFAULT_TRACE_VIEW_PREFERENCES,
  type TracePreferencesState,
} from 'sentry/views/performance/traceDetails/traceState/tracePreferences';
import {TraceStateProvider} from 'sentry/views/performance/traceDetails/traceState/traceStateProvider';
import {TraceWaterfall} from 'sentry/views/performance/traceDetails/traceWaterfall';
import {useTraceEventView} from 'sentry/views/performance/traceDetails/useTraceEventView';
import type {TraceViewQueryParams} from 'sentry/views/performance/traceDetails/useTraceQueryParams';
import type {UseTraceScrollToPath} from 'sentry/views/performance/traceDetails/useTraceScrollToPath';

import {getTraceHref} from './traceLink';

const TRACE_EMBED_PREFERENCES = {
  ...DEFAULT_TRACE_VIEW_PREFERENCES,
  compressed_timeline: false,
  drawer: {...DEFAULT_TRACE_VIEW_PREFERENCES.drawer, layoutOptions: [], minimized: true},
  layout: 'drawer bottom',
} satisfies TracePreferencesState;

const TRACE_ADDITIONAL_ATTRIBUTES = [
  'thread.id',
  'tags[performance.timeOrigin,number]',
  'gen_ai.operation.type',
  'http.response.status_code',
  'span.status',
];

function TraceWaterfallEmbed({
  traceId,
  timestamp,
  spanId,
}: EmbedOutput<'traceWaterfall'>) {
  const organization = useOrganization();
  const timestampSeconds = getTimeStampFromTableDateField(timestamp);

  // Deliberately not `useTraceQueryParams` — that reads the host page's query string first and
  // only falls back to what it is handed, so an embed rendered on a page that already carries
  // `?timestamp=`/`?statsPeriod=` would silently fetch the wrong window. The embed knows its own
  // bounds, so it passes them straight through.
  const queryParams = useMemo(
    (): TraceViewQueryParams => ({
      start: undefined,
      end: undefined,
      statsPeriod: undefined,
      timestamp: timestampSeconds,
    }),
    [timestampSeconds]
  );
  const traceEventView = useTraceEventView(traceId, queryParams);

  const trace = useTrace({
    additionalAttributes: TRACE_ADDITIONAL_ATTRIBUTES,
    // Both fetches read `location.search` on their own, independently of the query params built
    // above, so they need their own opt-out — otherwise a host `?eventId=`/`?node=`/`?start=`
    // still pins the wrong event or window.
    disableUrlSync: true,
    referrer: 'api.seer.trace-waterfall-embed',
    // Guarantees the focused span survives the trace's node limit, so a truncated trace does not
    // drop the one span Seer is pointing at.
    targetEventId: spanId,
    timestamp: timestampSeconds,
    traceSlug: traceId,
  });
  const meta = useTraceMeta(
    {traceSlug: traceId, timestamp: timestampSeconds},
    {disableUrlSync: true}
  );
  const webVitalMetrics = useTraceWebVitalMetrics({
    enabled: organization.features.includes('dashboards-web-vitals-trace-metrics'),
    queryParams,
    traceSlug: traceId,
  });
  const tree = useTraceTree({trace, replay: null, webVitalMetrics});
  const rootEventResults = useTraceRootEvent({
    tree,
    logs: undefined,
    timestamp: timestampSeconds,
    traceId,
  });

  const scrollToNode = useMemo(
    (): UseTraceScrollToPath =>
      spanId ? {eventId: spanId, path: [`span-${spanId}`]} : null,
    [spanId]
  );

  return (
    <TraceWaterfall
      disableUrlSync
      focusTargetOnLoad={false}
      hideIfNoData={false}
      meta={meta}
      organization={organization}
      replay={null}
      rootEventResults={rootEventResults}
      scrollToNode={scrollToNode}
      source="seer_embed"
      trace={trace}
      traceEventView={traceEventView}
      traceSlug={traceId}
      tree={tree}
    />
  );
}

// oxlint-disable-next-line @sentry/no-default-exports-outside-routes -- Existing lazy import outside routes.
export default function TraceWaterfallBlock(props: EmbedOutput<'traceWaterfall'>) {
  const organization = useOrganization();

  return (
    <SeerEmbedBlock
      href={getTraceHref(props, organization)}
      icon={IconSpan}
      linkLabel={t('View Trace')}
      testId="seer-trace-waterfall-embed"
      title={t('Trace %s', getShortEventId(props.traceId))}
    >
      <Container display="flex" height="400px" minWidth="0">
        <TraceStateProvider disableUrlSync initialPreferences={TRACE_EMBED_PREFERENCES}>
          <TraceWaterfallEmbed {...props} />
        </TraceStateProvider>
      </Container>
    </SeerEmbedBlock>
  );
}
