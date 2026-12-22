import {useOrganization} from 'sentry/utils/useOrganization';
import {SAMPLING_MODE} from 'sentry/views/explore/hooks/useProgressiveQuery';
import {useSpans} from 'sentry/views/insights/common/queries/useDiscover';
import {Referrer} from 'sentry/views/insights/pages/agents/utils/referrers';

interface UseSpansTableCountOptions {
  /** Counts the rows of the table, such as `count_unique(trace)` for one row per trace. */
  aggregate: 'count(span.duration)' | 'count_unique(trace)';
  query: string;
  enabled?: boolean;
}

/**
 * Counts every row that matches the query of a spans-backed table. Returns undefined
 * until the count is known.
 */
export function useSpansTableCount({
  aggregate,
  query,
  enabled = true,
}: UseSpansTableCountOptions): number | undefined {
  const organization = useOrganization();
  const {data} = useSpans(
    {
      search: query,
      fields: [aggregate],
      enabled: enabled && organization.features.includes('agents-table-counts'),
      // Without this, the request takes the table's cursor from the URL and skips past
      // its only row.
      cursor: '',
      samplingMode: SAMPLING_MODE.HIGH_ACCURACY,
      // Count the stored rows, because those are the ones that the table lists.
      extrapolationMode: 'none',
    },
    Referrer.TABLE_COUNT
  );
  return data[0]?.[aggregate];
}
