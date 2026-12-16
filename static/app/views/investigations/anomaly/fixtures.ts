import type {Anomaly, Evaluation, Series} from './types';

const minute = (offset: number) =>
  new Date(Date.UTC(2026, 11, 8, 9, 30 + offset)).toISOString();

export const rootSeries: Series = {
  environment: 'production',
  signal: 'outbound_http',
  dimensionValue: 'payments.example.com',
  metric: 'p95',
};

export const anomalyFixture: Anomaly = {
  projectId: '7',
  investigationId: '42',
  detectorId: '12',
  environment: rootSeries.environment,
  groupKey: 'slow-payments',
  urgency: 'low',
  isOpen: true,
  detectedAt: minute(3),
  evidence: {
    signal: rootSeries.signal,
    dimensionValue: rootSeries.dimensionValue,
    metric: rootSeries.metric,
    startedAt: minute(0),
    actual: 1040,
    expected: 20,
    confidence: 4.8,
    changeType: 'slowdown',
  },
  seriesQuery: {
    dataset: 'spans',
    query: 'span.op:http.client',
    aggregate: 'p95(span.duration)',
    group_by: 'span.domain',
  },
};

export function evaluationFixture(
  series = rootSeries,
  peak = 1040,
  offset = 0
): Evaluation {
  return {
    series,
    displayStart: minute(-9),
    displayEnd: minute(33),
    replayedTo: minute(31),
    shapesAvailable: true,
    quorumRequired: 3,
    quorumWindow: 5,
    opens: [
      {
        timestamp: minute(3),
        startedAt: minute(0),
        series: rootSeries,
        changeType: 'slowdown',
      },
      {
        timestamp: minute(5),
        startedAt: minute(2),
        series: {...rootSeries, signal: 'outbound_db', dimensionValue: 'orders'},
        changeType: 'slowdown',
      },
      {
        timestamp: minute(6),
        startedAt: minute(3),
        series: {
          ...rootSeries,
          signal: 'endpoints',
          dimensionValue: '/api/checkout/{orderId}/payment/',
        },
        changeType: 'slowdown',
      },
    ],
    minutes: Array.from({length: 40}, (_, i) => {
      const time = i - 9 - offset;
      const flagged = time >= 0 && time < 6;
      return {
        timestamp: minute(i - 9),
        actual: flagged ? peak * (1 - Math.abs(time - 3) / 5) : 20 + Math.sin(i) * 7,
        expected: 20,
        lower: 5,
        upper: 70 + Math.cos(i) * 15,
        quorumCount: Math.max(0, Math.min(time + 1, 5, 10 - time)),
        flagged,
        episodeOpen: time >= 3 && time < 15,
      };
    }),
  };
}
