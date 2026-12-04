import {OrganizationFixture} from 'sentry-fixture/organization';

import {parseQueryKey} from 'sentry/utils/api/apiQueryKey';
import {DiscoverDatasets} from 'sentry/utils/discover/types';
import {Dataset, EventTypes} from 'sentry/views/alerts/rules/metric/types';

import {DetectorTransactionsConfig} from './transactions';

describe('DetectorTransactionsConfig', () => {
  describe('getSeriesQueryOptions', () => {
    const organization = OrganizationFixture();

    it('queries the transactions dataset with the detector filters', () => {
      const key = DetectorTransactionsConfig.getSeriesQueryOptions({
        organization,
        aggregate: 'count()',
        interval: 60,
        query: 'transaction.duration:>0',
        environment: 'prod',
        projectId: '1',
        dataset: Dataset.TRANSACTIONS,
        eventTypes: [EventTypes.TRANSACTION],
        statsPeriod: '6h',
        comparisonDelta: undefined,
      }).queryKey;

      const {url, options} = parseQueryKey(key);
      expect(url).toBe(`/organizations/${organization.slug}/events-stats/`);
      const params = options?.query!;
      expect(params.dataset).toBe(DiscoverDatasets.TRANSACTIONS);
      expect(params.query).toBe('transaction.duration:>0');
      expect(params.interval).toBe('1m');
      expect(params.environment).toEqual(['prod']);
      expect(params.project).toEqual(['1']);
    });

    it('queries transactions for a legacy metrics detector', () => {
      const orgWithFeature = OrganizationFixture({
        features: ['on-demand-metrics-extraction', 'on-demand-metrics-ui'],
      });

      const key = DetectorTransactionsConfig.getSeriesQueryOptions({
        organization: orgWithFeature,
        aggregate: 'apdex()',
        interval: 60,
        query: 'transaction.duration:>0',
        environment: '',
        projectId: '1',
        dataset: Dataset.GENERIC_METRICS,
        eventTypes: [EventTypes.TRANSACTION],
        statsPeriod: '6h',
        comparisonDelta: undefined,
      }).queryKey;

      const {options} = parseQueryKey(key);
      const params = options.query!;
      expect(params.dataset).toBe(DiscoverDatasets.TRANSACTIONS);
      expect(params.useOnDemandMetrics).toBeUndefined();
      expect(params.query).toBe('transaction.duration:>0');
      expect(params.interval).toBe('1m');
    });
  });
});
