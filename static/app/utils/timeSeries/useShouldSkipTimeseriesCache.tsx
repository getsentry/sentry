import {defined} from 'sentry/utils/defined';
import {DiscoverDatasets} from 'sentry/utils/discover/types';
import {decodeScalar} from 'sentry/utils/queryString';
import {useLocation} from 'sentry/utils/useLocation';

// Keep in sync with CACHEABLE_DATASETS in src/sentry/api/helpers/timeseries_cache.py
const CACHEABLE_DATASETS = new Set<DiscoverDatasets>([
  DiscoverDatasets.SPANS,
  DiscoverDatasets.OURLOGS,
  DiscoverDatasets.TRACEMETRICS,
]);

/**
 * Debug-only: `?skipCache=1` (or `true`) in the URL bypasses the backend
 * timeseries cache, to compare cached and uncached results. Only datasets the
 * backend caches get the param.
 */
export function useShouldSkipTimeseriesCache(dataset: DiscoverDatasets | undefined) {
  const location = useLocation();
  const value = decodeScalar(location.query.skipCache);
  return (
    (value === '1' || value === 'true') &&
    defined(dataset) &&
    CACHEABLE_DATASETS.has(dataset)
  );
}
