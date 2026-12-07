import {MutableSearch} from 'sentry/utils/tokenizeSearch';
import {
  getWebVitalScoresFromTraceMetricsRow,
  WEB_VITAL_SCORE_COUNT_FIELDS,
  WEB_VITAL_SCORE_FIELDS,
  webVitalScoreCountField,
  webVitalScoreField,
} from 'sentry/views/dashboards/utils/webVitalTraceMetricFields';
import {Referrer} from 'sentry/views/insights/browser/webVitals/referrers';
import {DEFAULT_QUERY_FILTER} from 'sentry/views/insights/browser/webVitals/settings';
import {ORDER, type WebVitals} from 'sentry/views/insights/browser/webVitals/types';
import {
  getBrowserFilter,
  getMetricsSearch,
  type DeviceType,
} from 'sentry/views/insights/browser/webVitals/utils/deviceType';
import type {BrowserType} from 'sentry/views/insights/browser/webVitals/utils/queryParameterDecoders/browserType';
import {
  useSpans,
  useTraceMetrics,
} from 'sentry/views/insights/common/queries/useDiscover';
import {SpanFields, type SubregionCode} from 'sentry/views/insights/types';

type Props = {
  browserTypes?: BrowserType[];
  deviceType?: DeviceType;
  metricsQuery?: string;
  subregions?: SubregionCode[];
  transaction?: string;
  weightWebVital?: WebVitals | 'total';
};

export const useProjectWebVitalsScoresQuery = ({
  transaction,
  weightWebVital = 'total',
  browserTypes,
  deviceType,
  subregions,
  metricsQuery,
}: Props = {}) => {
  const isMetrics = metricsQuery !== undefined;
  const search = new MutableSearch([]);
  if (transaction) {
    search.addFilterValue('transaction', transaction);
  }
  const browserFilter = getBrowserFilter(browserTypes, deviceType);
  if (browserFilter) {
    search.addFilterValueList(browserFilter.key, browserFilter.values);
  }
  if (subregions?.length) {
    search.addFilterValueList(SpanFields.USER_GEO_SUBREGION, subregions);
  }

  const result = useSpans(
    {
      enabled: !isMetrics,
      cursor: '',
      limit: 50,
      search: [DEFAULT_QUERY_FILTER, search.formatString()].join(' ').trim(),
      fields: [
        'performance_score(measurements.score.lcp)',
        'performance_score(measurements.score.fcp)',
        'performance_score(measurements.score.cls)',
        'performance_score(measurements.score.inp)',
        'performance_score(measurements.score.ttfb)',
        'performance_score(measurements.score.total)',
        'avg(measurements.score.weight.lcp)',
        'avg(measurements.score.weight.fcp)',
        'avg(measurements.score.weight.cls)',
        'avg(measurements.score.weight.inp)',
        'avg(measurements.score.weight.ttfb)',
        'count()',
        'count_scores(measurements.score.total)',
        'count_scores(measurements.score.lcp)',
        'count_scores(measurements.score.fcp)',
        'count_scores(measurements.score.cls)',
        'count_scores(measurements.score.ttfb)',
        'count_scores(measurements.score.inp)',
        ...(weightWebVital === 'total'
          ? []
          : [`sum(measurements.score.weight.${weightWebVital})` as const]),
      ],
    },
    Referrer.WEB_VITAL_PROJECT_SCORES
  );

  const finalData: Array<
    (typeof result.data)[0] & {'avg(measurements.score.total)': number}
  > = result.data.map(row => {
    // Map performance_score(measurements.score.total) to avg(measurements.score.total) so we don't have to handle both keys in the UI
    return {
      ...row,
      'avg(measurements.score.total)': row['performance_score(measurements.score.total)'],
    };
  });

  const metrics = useTraceMetrics(
    {
      enabled: isMetrics,
      search: getMetricsSearch(metricsQuery, browserTypes, deviceType),
      limit: 1,
      fields: [...WEB_VITAL_SCORE_FIELDS, ...WEB_VITAL_SCORE_COUNT_FIELDS],
    },
    Referrer.WEB_VITAL_PROJECT_SCORES
  );

  if (isMetrics) {
    // Key the rows like the spans rows so callers read one shape
    const data = metrics.data.map(row => {
      const totalScore =
        (getWebVitalScoresFromTraceMetricsRow(row).totalScore ?? 0) / 100;
      return {
        ...Object.fromEntries(
          ORDER.flatMap(vital => [
            [
              `performance_score(measurements.score.${vital})`,
              Number(row[webVitalScoreField(vital)] ?? 0),
            ],
            [
              `count_scores(measurements.score.${vital})`,
              Number(row[webVitalScoreCountField(vital)] ?? 0),
            ],
          ])
        ),
        'performance_score(measurements.score.total)': totalScore,
        'avg(measurements.score.total)': totalScore,
      } as (typeof finalData)[number];
    });
    return {...metrics, data};
  }

  return {...result, data: finalData};
};
