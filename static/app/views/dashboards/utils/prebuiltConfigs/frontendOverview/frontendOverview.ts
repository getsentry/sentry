import {t} from 'sentry/locale';
import {FieldKind} from 'sentry/utils/fields';
import {MutableSearch} from 'sentry/utils/tokenizeSearch';
import {
  DisplayType,
  WidgetType,
  type GlobalFilter,
  type Widget,
} from 'sentry/views/dashboards/types';
import type {
  PrebuiltDashboard,
  PrebuiltWidget,
} from 'sentry/views/dashboards/utils/prebuiltConfigs';
import {
  WIDGET_COLUMN_LABELS,
  TABLE_MIN_HEIGHT,
} from 'sentry/views/dashboards/utils/prebuiltConfigs/settings';
import {spaceWidgetsEquallyOnRow} from 'sentry/views/dashboards/utils/prebuiltConfigs/utils/spaceWidgetsEquallyOnRow';
import {
  SCORE_BREAKDOWN_WHEEL_TRACE_METRICS_WIDGET,
  SCORE_BREAKDOWN_WHEEL_WIDGET,
} from 'sentry/views/dashboards/widgetLibrary/webVitalsWidgets';
import {getResourcesEventViewQuery} from 'sentry/views/insights/browser/common/queries/useResourcesQuery';
import {DEFAULT_RESOURCE_TYPES} from 'sentry/views/insights/browser/resources/settings';
import {OVERVIEW_PAGE_ALLOWED_OPS as BACKEND_OVERVIEW_PAGE_ALLOWED_OPS} from 'sentry/views/insights/pages/backend/settings';
import {
  OVERVIEW_PAGE_ALLOWED_OPS as FRONTEND_OVERVIEW_PAGE_OPS,
  WEB_VITALS_OPS,
} from 'sentry/views/insights/pages/frontend/settings';
import {SpanFields} from 'sentry/views/insights/types';

import {DASHBOARD_DESCRIPTION, DASHBOARD_TITLE, FRONTEND_SDK_NAMES} from './settings';

const BASE_QUERY = new MutableSearch('');
BASE_QUERY.addOp('(');
BASE_QUERY.addFilterValue('span.op', `[${FRONTEND_OVERVIEW_PAGE_OPS.join(',')}]`);
BASE_QUERY.addOp('OR');
BASE_QUERY.addFilterValue('sdk.name', `[${FRONTEND_SDK_NAMES.join(',')}]`);
BASE_QUERY.addOp(')');
BASE_QUERY.addFilterValues('!span.op', BACKEND_OVERVIEW_PAGE_ALLOWED_OPS);
BASE_QUERY.addFilterValue(SpanFields.IS_TRANSACTION, 'true');

function tableQuery(ops: string[]) {
  const query = new MutableSearch('');
  query.addFilterValues('!span.op', BACKEND_OVERVIEW_PAGE_ALLOWED_OPS);
  query.addOp('(');
  query.addFilterValue('span.op', `[${ops.join(',')}]`);
  query.addOp('OR');
  query.addFilterValue('sdk.name', `[${FRONTEND_SDK_NAMES.join(',')}]`);
  query.addOp(')');
  return query.formatString();
}

const ASSETS_BY_TIME_SPENT_QUERY = getResourcesEventViewQuery(
  {},
  DEFAULT_RESOURCE_TYPES
).join(' ');
const assetsByTimeSpentQuery = new MutableSearch(
  `has:${SpanFields.NORMALIZED_DESCRIPTION} ${ASSETS_BY_TIME_SPENT_QUERY}`
);

const firstRowWidgets = (wheel: Widget) =>
  spaceWidgetsEquallyOnRow(
    [
      {
        id: 'throughput-widget',
        title: t('Transaction Throughput'),
        displayType: DisplayType.LINE,
        interval: '5m',
        queries: [
          {
            name: '',
            fields: ['epm()'],
            aggregates: ['epm()'],
            columns: [],
            fieldAliases: [],
            conditions: BASE_QUERY.formatString(),
            orderby: '-epm()',
          },
        ],
        widgetType: WidgetType.SPANS,
      },
      {
        id: 'duration-widget',
        title: t('Transaction Duration'),
        displayType: DisplayType.LINE,
        interval: '5m',
        queries: [
          {
            name: '',
            fields: [
              `p50(${SpanFields.SPAN_DURATION})`,
              `p75(${SpanFields.SPAN_DURATION})`,
              `p95(${SpanFields.SPAN_DURATION})`,
            ],
            aggregates: [
              `p50(${SpanFields.SPAN_DURATION})`,
              `p75(${SpanFields.SPAN_DURATION})`,
              `p95(${SpanFields.SPAN_DURATION})`,
            ],
            columns: [],
            fieldAliases: [],
            conditions: BASE_QUERY.formatString(),
            orderby: `-p50(${SpanFields.SPAN_DURATION})`,
          },
        ],
        widgetType: WidgetType.SPANS,
      },
      wheel,
    ],
    0
  );

const SECOND_ROW_WIDGETS = spaceWidgetsEquallyOnRow(
  [
    {
      id: 'issue-counts',
      title: t('Issue Counts'),
      displayType: DisplayType.BAR,
      widgetType: WidgetType.ISSUE,
      interval: '5m',
      queries: [
        {
          name: '',
          conditions: '',
          fields: ['count(new_issues)', 'count(resolved_issues)'],
          aggregates: ['count(new_issues)', 'count(resolved_issues)'],
          columns: [],
          orderby: '',
        },
      ],
    },
    {
      id: 'assets-by-time-spent-widget',
      title: t('Assets by Time Spent'),
      displayType: DisplayType.LINE,
      widgetType: WidgetType.SPANS,
      interval: '5m',
      legendType: 'breakdown',
      limit: 3,
      queries: [
        {
          name: '',
          conditions: assetsByTimeSpentQuery.formatString(),
          fields: ['p75(span.duration)'],
          aggregates: ['p75(span.duration)'],
          columns: [SpanFields.NORMALIZED_DESCRIPTION],
          orderby: '-sum(span.duration)',
          linkedDashboards: [
            {
              dashboardId: '-1',
              field: SpanFields.NORMALIZED_DESCRIPTION,
              staticDashboardId: 25,
            },
          ],
        },
      ],
    },
    {
      id: 'network-requests-by-time-spent-widget',
      title: t('Network Requests by Time Spent'),
      displayType: DisplayType.LINE,
      widgetType: WidgetType.SPANS,
      interval: '5m',
      legendType: 'breakdown',
      limit: 3,
      queries: [
        {
          name: '',
          conditions: `${SpanFields.SPAN_CATEGORY}:http`,
          fields: ['p75(span.duration)'],
          aggregates: ['p75(span.duration)'],
          columns: [SpanFields.SPAN_DOMAIN],
          orderby: '-sum(span.duration)',
          linkedDashboards: [
            {dashboardId: '-1', field: SpanFields.SPAN_DOMAIN, staticDashboardId: 5},
          ],
        },
      ],
    },
  ],
  2,
  {h: 3, minH: 3}
);

const TABLE_COLUMNS = [
  SpanFields.IS_STARRED_TRANSACTION,
  SpanFields.TRANSACTION,
  SpanFields.PROJECT,
];

const TABLE_AGGREGATES = [
  'equation|tpm()',
  `equation|p50_if(\`${SpanFields.IS_TRANSACTION}:true\`,${SpanFields.SPAN_DURATION})`,
  `equation|p75_if(\`${SpanFields.IS_TRANSACTION}:true\`,${SpanFields.SPAN_DURATION})`,
  `equation|p95_if(\`${SpanFields.IS_TRANSACTION}:true\`,${SpanFields.SPAN_DURATION})`,
  `equation|failure_rate_if(${SpanFields.IS_TRANSACTION},equals,true)`,
  `count_unique(${SpanFields.USER})`,
  `equation|sum_if(\`${SpanFields.IS_TRANSACTION}:true\`,${SpanFields.SPAN_DURATION})`,
];

const TABLE_FIELD_ALIASES = [
  '',
  t('Transaction'),
  t('Project'),
  t('TPM'),
  WIDGET_COLUMN_LABELS.p50,
  WIDGET_COLUMN_LABELS.p75,
  WIDGET_COLUMN_LABELS.p95,
  t('Failure Rate'),
  t('Users'),
  WIDGET_COLUMN_LABELS.timeSpent,
];

const SCORE_COLUMN = 'performance_score(measurements.score.total)';

// The score column reads web vital spans, so when web vitals come from trace
// metrics the table drops it and those spans, and the wheel carries the score.
function transactionsTable(withScore: boolean): PrebuiltWidget {
  const aggregates = withScore ? [...TABLE_AGGREGATES, SCORE_COLUMN] : TABLE_AGGREGATES;
  const fields = [...TABLE_COLUMNS, ...aggregates];
  return {
    id: 'frontend-overview-table',
    title: t('Transactions'),
    displayType: DisplayType.TABLE,
    widgetType: WidgetType.SPANS,
    interval: '5m',
    tableWidths: fields.map(() => -1),
    queries: [
      {
        name: '',
        conditions: tableQuery(
          withScore
            ? [...FRONTEND_OVERVIEW_PAGE_OPS, ...WEB_VITALS_OPS]
            : FRONTEND_OVERVIEW_PAGE_OPS
        ),
        aggregates,
        fields,
        fieldAliases: withScore
          ? [...TABLE_FIELD_ALIASES, t('Performance Score')]
          : TABLE_FIELD_ALIASES,
        columns: TABLE_COLUMNS,
        orderby: `-equation|sum_if(\`${SpanFields.IS_TRANSACTION}:true\`,${SpanFields.SPAN_DURATION})`,
      },
    ],
    layout: {x: 0, y: 7, w: 6, h: 6, minH: TABLE_MIN_HEIGHT},
  };
}

const TRANSACTION_FILTER: Omit<GlobalFilter, 'dataset'> = {
  tag: {key: SpanFields.TRANSACTION, name: SpanFields.TRANSACTION, kind: FieldKind.TAG},
  value: '',
};

function makeConfig(webVitalsFromMetrics: boolean): PrebuiltDashboard {
  return {
    dateCreated: '',
    projects: [],
    title: DASHBOARD_TITLE,
    description: DASHBOARD_DESCRIPTION,
    filters: {
      globalFilter: [
        {dataset: WidgetType.SPANS, ...TRANSACTION_FILTER},
        ...(webVitalsFromMetrics
          ? [{dataset: WidgetType.TRACEMETRICS, ...TRANSACTION_FILTER}]
          : []),
      ],
    },
    widgets: [
      ...firstRowWidgets(
        webVitalsFromMetrics
          ? SCORE_BREAKDOWN_WHEEL_TRACE_METRICS_WIDGET
          : SCORE_BREAKDOWN_WHEEL_WIDGET
      ),
      ...SECOND_ROW_WIDGETS,
      transactionsTable(!webVitalsFromMetrics),
    ],
    onboarding: {
      type: 'overview',
      requiredProjectFlags: ['firstTransactionEvent'],
      description: 'Get started with frontend tracing',
    },
  };
}

export const FRONTEND_OVERVIEW_PREBUILT_CONFIG = makeConfig(false);

/** Web vitals from trace metrics, for orgs on `dashboards-web-vitals-trace-metrics`. */
export const FRONTEND_OVERVIEW_TRACE_METRICS_PREBUILT_CONFIG = makeConfig(true);
