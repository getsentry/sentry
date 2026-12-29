import {
  AnomalyDetectionConditionGroupFixture,
  MetricDetectorFixture,
  SnubaQueryDataSourceFixture,
} from 'sentry-fixture/detectors';

import {Stack} from '@sentry/scraps/layout';

import {
  DataConditionGroupLogicType,
  DataConditionType,
  DetectorPriorityLevel,
} from 'sentry/types/workflowEngine/dataConditions';
import type {
  MetricConditionGroup,
  MetricDetector,
  SnubaQuery,
} from 'sentry/types/workflowEngine/detectors';
import {Dataset, EventTypes} from 'sentry/views/alerts/rules/metric/types';

import {MonitorSummary} from './monitorSummary';
import {AutomationSnapshotFrame, SNAPSHOT_TAGS} from './snapshotTestUtils';

function source(snubaQuery: Partial<SnubaQuery>): MetricDetector['dataSources'] {
  const base = SnubaQueryDataSourceFixture();
  return [
    {
      ...base,
      queryObj: {
        ...base.queryObj,
        snubaQuery: {...base.queryObj.snubaQuery, timeWindow: 3600, ...snubaQuery},
      },
    },
  ];
}

function thresholds(
  type: DataConditionType,
  levels: Array<[DetectorPriorityLevel, number]>
): MetricConditionGroup {
  return {
    id: '1',
    logicType: DataConditionGroupLogicType.ANY,
    conditions: levels.map(([conditionResult, comparison], index) => ({
      id: String(index),
      type,
      comparison,
      conditionResult,
    })),
  };
}

const SPANS = {
  dataset: Dataset.EVENTS_ANALYTICS_PLATFORM,
  eventTypes: [EventTypes.TRACE_ITEM_SPAN],
};
const HIGH = DetectorPriorityLevel.HIGH;

const MONITORS = [
  MetricDetectorFixture({
    name: 'Error count',
    dataSources: source({}),
    conditionGroup: thresholds(DataConditionType.GREATER, [[HIGH, 15000]]),
  }),
  MetricDetectorFixture({
    name: 'One error, at least',
    dataSources: source({timeWindow: 300}),
    conditionGroup: thresholds(DataConditionType.GREATER_OR_EQUAL, [[HIGH, 1]]),
  }),
  MetricDetectorFixture({
    name: 'Affected users',
    dataSources: source({aggregate: 'count_unique(tags[sentry:user])'}),
    conditionGroup: thresholds(DataConditionType.GREATER, [[HIGH, 100]]),
  }),
  MetricDetectorFixture({
    name: 'Span duration with two thresholds, in an environment',
    dataSources: source({...SPANS, aggregate: 'p75(span.duration)', environment: 'prod'}),
    conditionGroup: thresholds(DataConditionType.GREATER, [
      [HIGH, 2000],
      [DetectorPriorityLevel.MEDIUM, 1500],
    ]),
  }),
  MetricDetectorFixture({
    name: 'Transactions counted on spans',
    dataSources: source({
      ...SPANS,
      aggregate: 'count(span.duration)',
      query: 'is_transaction:true',
      timeWindow: 600,
    }),
    conditionGroup: thresholds(DataConditionType.LESS, [[HIGH, 4]]),
  }),
  MetricDetectorFixture({
    name: 'Log count',
    dataSources: source({
      dataset: Dataset.EVENTS_ANALYTICS_PLATFORM,
      eventTypes: [EventTypes.TRACE_ITEM_LOG],
      aggregate: 'count(message)',
    }),
    conditionGroup: thresholds(DataConditionType.GREATER, [[HIGH, 500]]),
  }),
  MetricDetectorFixture({
    name: 'Failure rate',
    dataSources: source({
      dataset: Dataset.TRANSACTIONS,
      eventTypes: [EventTypes.TRANSACTION],
      aggregate: 'failure_rate()',
    }),
    conditionGroup: thresholds(DataConditionType.GREATER, [[HIGH, 0.05]]),
  }),
  MetricDetectorFixture({
    name: 'Crash-free sessions',
    dataSources: source({
      dataset: Dataset.METRICS,
      eventTypes: [EventTypes.SESSION],
      aggregate: 'crash_free_rate(session)',
    }),
    conditionGroup: thresholds(DataConditionType.LESS_OR_EQUAL, [[HIGH, 99.5]]),
  }),
  MetricDetectorFixture({
    name: 'Aggregate with no wording',
    dataSources: source({...SPANS, aggregate: 'sum(gen_ai.usage.total_tokens)'}),
    conditionGroup: thresholds(DataConditionType.GREATER, [[HIGH, 12500]]),
  }),
  MetricDetectorFixture({
    name: 'Percent change',
    config: {detectionType: 'percent', comparisonDelta: 30 * 86400},
    dataSources: source({}),
    conditionGroup: thresholds(DataConditionType.GREATER, [[HIGH, 100.1]]),
  }),
  MetricDetectorFixture({
    name: 'Anomaly',
    config: {detectionType: 'dynamic'},
    dataSources: source({}),
    conditionGroup: AnomalyDetectionConditionGroupFixture(),
  }),
];

describe('MonitorSummary', () => {
  it.snapshot(
    'trigger-sentences',
    () => (
      <AutomationSnapshotFrame width={600}>
        <Stack gap="lg">
          {MONITORS.map(monitor => (
            <MonitorSummary key={monitor.name} monitor={monitor} />
          ))}
        </Stack>
      </AutomationSnapshotFrame>
    ),
    {viewport: 600, tags: SNAPSHOT_TAGS}
  );
});
