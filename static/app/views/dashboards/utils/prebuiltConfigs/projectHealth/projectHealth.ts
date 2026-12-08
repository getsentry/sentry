import {t} from 'sentry/locale';
import {DisplayType, WidgetType} from 'sentry/views/dashboards/types';
import type {
  PrebuiltDashboard,
  PrebuiltWidget,
} from 'sentry/views/dashboards/utils/prebuiltConfigs';
import {TABLE_MIN_HEIGHT} from 'sentry/views/dashboards/utils/prebuiltConfigs/settings';
import {spaceWidgetsEquallyOnRow} from 'sentry/views/dashboards/utils/prebuiltConfigs/utils/spaceWidgetsEquallyOnRow';
import {SpanFields} from 'sentry/views/insights/types';

import {DASHBOARD_DESCRIPTION, DASHBOARD_TITLE} from './settings';

const TRANSACTION_FILTER = `${SpanFields.IS_TRANSACTION}:true`;
const APDEX = `apdex(${SpanFields.SPAN_DURATION},300)`;

const CRASH_FREE_SESSIONS_DESCRIPTION = t('Percentage of non-crashed sessions');
const CRASH_FREE_USERS_DESCRIPTION = t(
  'Percentage of unique users with non-crashed sessions'
);
const APDEX_DESCRIPTION = t(
  'Apdex is the ratio of both satisfactory and tolerable response times to all response times, with a 300ms threshold.'
);
const ANR_RATE_DESCRIPTION = t(
  'Percentage of unique users that experienced a fatal App Not Responding (ANR) error or a fatal App Hang'
);

const SCORE_CARD_WIDGETS = spaceWidgetsEquallyOnRow(
  [
    {
      id: 'crash-free-sessions-big-number',
      title: t('Crash Free Sessions'),
      description: CRASH_FREE_SESSIONS_DESCRIPTION,
      displayType: DisplayType.BIG_NUMBER,
      widgetType: WidgetType.RELEASE,
      interval: '5m',
      queries: [
        {
          name: '',
          fields: ['crash_free_rate(session)'],
          aggregates: ['crash_free_rate(session)'],
          columns: [],
          conditions: '',
          orderby: '',
        },
      ],
    },
    {
      id: 'crash-free-users-big-number',
      title: t('Crash Free Users'),
      description: CRASH_FREE_USERS_DESCRIPTION,
      displayType: DisplayType.BIG_NUMBER,
      widgetType: WidgetType.RELEASE,
      interval: '5m',
      queries: [
        {
          name: '',
          fields: ['crash_free_rate(user)'],
          aggregates: ['crash_free_rate(user)'],
          columns: [],
          conditions: '',
          orderby: '',
        },
      ],
    },
    {
      id: 'apdex-big-number',
      title: t('Apdex'),
      description: APDEX_DESCRIPTION,
      displayType: DisplayType.BIG_NUMBER,
      widgetType: WidgetType.SPANS,
      interval: '5m',
      queries: [
        {
          name: '',
          fields: [APDEX],
          aggregates: [APDEX],
          columns: [],
          conditions: TRANSACTION_FILTER,
          orderby: '',
        },
      ],
    },
  ],
  0,
  {h: 1, minH: 1}
);

const STABILITY_WIDGETS = spaceWidgetsEquallyOnRow(
  [
    {
      id: 'crash-free-sessions-chart',
      title: t('Crash Free Sessions'),
      description: CRASH_FREE_SESSIONS_DESCRIPTION,
      displayType: DisplayType.LINE,
      widgetType: WidgetType.RELEASE,
      interval: '5m',
      axisRange: 'dataMin',
      queries: [
        {
          name: '',
          fields: ['crash_free_rate(session)'],
          aggregates: ['crash_free_rate(session)'],
          columns: [],
          conditions: '',
          orderby: '',
        },
      ],
    },
    {
      id: 'crash-free-users-chart',
      title: t('Crash Free Users'),
      description: CRASH_FREE_USERS_DESCRIPTION,
      displayType: DisplayType.LINE,
      widgetType: WidgetType.RELEASE,
      interval: '5m',
      axisRange: 'dataMin',
      queries: [
        {
          name: '',
          fields: ['crash_free_rate(user)'],
          aggregates: ['crash_free_rate(user)'],
          columns: [],
          conditions: '',
          orderby: '',
        },
      ],
    },
  ],
  1
);

const VOLUME_WIDGETS = spaceWidgetsEquallyOnRow(
  [
    {
      id: 'number-of-errors',
      title: t('Number of Errors'),
      displayType: DisplayType.BAR,
      widgetType: WidgetType.ERRORS,
      interval: '1h',
      queries: [
        {
          name: '',
          fields: ['count()'],
          aggregates: ['count()'],
          columns: [],
          conditions: '',
          orderby: '',
        },
      ],
    },
    {
      id: 'number-of-sessions',
      title: t('Number of Sessions'),
      displayType: DisplayType.AREA,
      widgetType: WidgetType.RELEASE,
      interval: '5m',
      queries: [
        {
          name: '',
          fields: ['session.status', 'sum(session)'],
          aggregates: ['sum(session)'],
          columns: ['session.status'],
          conditions: '',
          orderby: '',
        },
      ],
    },
  ],
  3
);

const PERFORMANCE_WIDGETS = spaceWidgetsEquallyOnRow(
  [
    {
      id: 'apdex-chart',
      title: t('Apdex'),
      description: APDEX_DESCRIPTION,
      displayType: DisplayType.LINE,
      widgetType: WidgetType.SPANS,
      interval: '5m',
      queries: [
        {
          name: '',
          fields: [APDEX],
          aggregates: [APDEX],
          columns: [],
          conditions: TRANSACTION_FILTER,
          orderby: '',
        },
      ],
    },
    {
      id: 'failure-rate',
      title: t('Failure Rate'),
      description: t(
        'Failure rate is the percentage of recorded transactions that had a known and unsuccessful status.'
      ),
      displayType: DisplayType.LINE,
      widgetType: WidgetType.SPANS,
      interval: '5m',
      queries: [
        {
          name: '',
          fields: ['failure_rate()'],
          aggregates: ['failure_rate()'],
          columns: [],
          conditions: TRANSACTION_FILTER,
          orderby: '',
        },
      ],
    },
  ],
  5
);

const THROUGHPUT_WIDGETS = spaceWidgetsEquallyOnRow(
  [
    {
      id: 'transactions-per-minute',
      title: t('Transactions Per Minute'),
      displayType: DisplayType.LINE,
      widgetType: WidgetType.SPANS,
      interval: '5m',
      queries: [
        {
          name: '',
          fields: ['epm()'],
          aggregates: ['epm()'],
          columns: [],
          conditions: TRANSACTION_FILTER,
          orderby: '',
        },
      ],
    },
    {
      id: 'number-of-transactions',
      title: t('Number of Transactions'),
      displayType: DisplayType.BAR,
      widgetType: WidgetType.SPANS,
      interval: '1h',
      queries: [
        {
          name: '',
          fields: [`count(${SpanFields.SPAN_DURATION})`],
          aggregates: [`count(${SpanFields.SPAN_DURATION})`],
          columns: [],
          conditions: TRANSACTION_FILTER,
          orderby: '',
        },
      ],
    },
  ],
  7
);

const ANR_WIDGETS = spaceWidgetsEquallyOnRow(
  [
    {
      id: 'anr-rate',
      title: t('ANR / App Hang Rate'),
      description: ANR_RATE_DESCRIPTION,
      displayType: DisplayType.BAR,
      widgetType: WidgetType.RELEASE,
      interval: '5m',
      queries: [
        {
          name: '',
          fields: ['anr_rate()'],
          aggregates: ['anr_rate()'],
          columns: [],
          conditions: '',
          orderby: '',
        },
      ],
    },
    {
      id: 'foreground-anr-rate',
      title: t('Foreground ANR Rate'),
      description: t(
        'Percentage of unique users that experienced a fatal App Not Responding (ANR) error when the app was running in the foreground'
      ),
      displayType: DisplayType.BAR,
      widgetType: WidgetType.RELEASE,
      interval: '5m',
      queries: [
        {
          name: '',
          fields: ['foreground_anr_rate()'],
          aggregates: ['foreground_anr_rate()'],
          columns: [],
          conditions: '',
          orderby: '',
        },
      ],
    },
  ],
  9
);

const ISSUES_TABLE: PrebuiltWidget = {
  id: 'issues-table',
  title: t('Issues'),
  displayType: DisplayType.TABLE,
  widgetType: WidgetType.ISSUE,
  interval: '5m',
  queries: [
    {
      name: '',
      fields: ['issue', 'assignee', 'title'],
      aggregates: [],
      columns: ['issue', 'assignee', 'title'],
      conditions: '',
      orderby: 'freq',
    },
  ],
  layout: {x: 0, y: 11, w: 6, h: 3, minH: TABLE_MIN_HEIGHT},
};

export const PROJECT_HEALTH_PREBUILT_CONFIG: PrebuiltDashboard = {
  dateCreated: '',
  filters: {},
  projects: [],
  title: DASHBOARD_TITLE,
  description: DASHBOARD_DESCRIPTION,
  widgets: [
    ...SCORE_CARD_WIDGETS,
    ...STABILITY_WIDGETS,
    ...VOLUME_WIDGETS,
    ...PERFORMANCE_WIDGETS,
    ...THROUGHPUT_WIDGETS,
    ...ANR_WIDGETS,
    ISSUES_TABLE,
  ],
};
