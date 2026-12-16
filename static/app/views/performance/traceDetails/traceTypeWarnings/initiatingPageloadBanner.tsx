import {IconLink} from '@sentry/icons/link';

import {Alert} from '@sentry/scraps/alert';
import {LinkButton} from '@sentry/scraps/button';
import {Text} from '@sentry/scraps/text';

import {t, tct} from 'sentry/locale';
import {useLocation} from 'sentry/utils/useLocation';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useSpans} from 'sentry/views/insights/common/queries/useDiscover';
import {SERVER_TRACE_ATTRIBUTE} from 'sentry/views/performance/traceDetails/traceApi/useLinkedServerTraces';
import type {TraceTree} from 'sentry/views/performance/traceDetails/traceModels/traceTree';
import {getTraceDetailsUrl} from 'sentry/views/performance/traceDetails/traceUrl';

const SEARCH_WINDOW_SECONDS = 10 * 60;

/**
 * Seen from the server side: when a browser `browser.request` span links to this trace with a
 * `server_trace` link, this trace handled a page load that has its own browser trace.
 */
export function InitiatingPageloadBanner({
  traceSlug,
  tree,
}: {
  traceSlug: string;
  tree: TraceTree;
}) {
  const organization = useOrganization();
  const location = useLocation();
  const traceStart = (tree.root.space[0] ?? 0) / 1e3;

  const {data} = useSpans(
    {
      search: `${SERVER_TRACE_ATTRIBUTE}:${traceSlug}-*`,
      fields: ['id', 'trace', 'transaction', 'timestamp'],
      limit: 1,
      enabled: tree.type === 'trace' && traceStart > 0,
      projectIds: [],
      pageFilters: {
        environments: [],
        projects: [-1],
        datetime: {
          start: new Date((traceStart - SEARCH_WINDOW_SECONDS) * 1000).toISOString(),
          end: new Date((traceStart + SEARCH_WINDOW_SECONDS) * 1000).toISOString(),
          period: null,
          utc: true,
        },
      },
      queryWithoutPageFilters: true,
    },
    'api.trace-view.initiating-pageload'
  );

  const browserRequest = data?.[0];
  if (!browserRequest?.trace || browserRequest.trace === traceSlug) {
    return null;
  }

  return (
    <Alert
      variant="info"
      icon={<IconLink />}
      trailingItems={
        <LinkButton
          size="xs"
          to={getTraceDetailsUrl({
            organization,
            traceSlug: browserRequest.trace,
            spanId: browserRequest.id,
            dateSelection: {},
            timestamp: browserRequest.timestamp,
            location,
          })}
        >
          {t('View browser trace')}
        </LinkButton>
      }
    >
      <Text as="p">
        {tct(
          'This server trace handled the document request of a page load. The browser started that request, so the page load [transaction] is in its own trace, where these spans show up under its [op:browser.request] span.',
          {transaction: <Text bold>{browserRequest.transaction}</Text>, op: <code />}
        )}
      </Text>
    </Alert>
  );
}
