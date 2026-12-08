import {t} from 'sentry/locale';
import {DisplayType, WidgetType} from 'sentry/views/dashboards/types';
import type {
  PrebuiltDashboard,
  PrebuiltWidget,
} from 'sentry/views/dashboards/utils/prebuiltConfigs';
import {SpanFields} from 'sentry/views/insights/types';

import {DASHBOARD_DESCRIPTION, DASHBOARD_TITLE} from './settings';

const CRASH_FREE_SESSIONS_DESCRIPTION = t('Percentage of non-crashed sessions');
const CRASH_FREE_USERS_DESCRIPTION = t(
  'Percentage of unique users with non-crashed sessions'
);
const ANR_RATE_DESCRIPTION = t(
  'Percentage of unique users that experienced a fatal App Not Responding (ANR) error.'
);

const WIDGETS: PrebuiltWidget[] = [
  {
    id: 'crash-free-sessions-big-number',
    title: t('Crash Free Sessions'),
    description: CRASH_FREE_SESSIONS_DESCRIPTION,
    displayType: DisplayType.BIG_NUMBER,
    widgetType: WidgetType.RELEASE,
    interval: '1h',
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
    layout: {x: 0, y: 0, w: 3, h: 1, minH: 1},
  },
  {
    id: 'crash-free-users-big-number',
    title: t('Crash Free Users'),
    description: CRASH_FREE_USERS_DESCRIPTION,
    displayType: DisplayType.BIG_NUMBER,
    widgetType: WidgetType.RELEASE,
    interval: '1h',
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
    layout: {x: 3, y: 0, w: 3, h: 1, minH: 1},
  },
  {
    id: 'crash-free-sessions-chart',
    title: t('Crash Free Sessions'),
    description: CRASH_FREE_SESSIONS_DESCRIPTION,
    displayType: DisplayType.LINE,
    widgetType: WidgetType.RELEASE,
    interval: '1h',
    queries: [
      {
        name: '',
        fields: ['crash_free_rate(session)'],
        aggregates: ['crash_free_rate(session)'],
        columns: [],
        conditions: '',
        orderby: 'crash_free_rate(session)',
      },
    ],
    layout: {x: 0, y: 1, w: 3, h: 2, minH: 2},
  },
  {
    id: 'crash-free-users-chart',
    title: t('Crash Free Users'),
    description: CRASH_FREE_USERS_DESCRIPTION,
    displayType: DisplayType.LINE,
    widgetType: WidgetType.RELEASE,
    interval: '1h',
    queries: [
      {
        name: '',
        fields: ['crash_free_rate(user)'],
        aggregates: ['crash_free_rate(user)'],
        columns: [],
        conditions: '',
        orderby: 'crash_free_rate(user)',
      },
    ],
    layout: {x: 3, y: 1, w: 3, h: 2, minH: 2},
  },
  {
    id: 'number-of-releases',
    title: t('Number of Releases'),
    displayType: DisplayType.BIG_NUMBER,
    widgetType: WidgetType.ERRORS,
    interval: '1h',
    queries: [
      {
        name: '',
        fields: ['count_unique(release)'],
        aggregates: ['count_unique(release)'],
        columns: [],
        conditions: '',
        orderby: '',
      },
    ],
    layout: {x: 0, y: 3, w: 3, h: 1, minH: 1},
  },
  {
    id: 'anr-rate-big-number',
    title: t('ANR Rate'),
    description: ANR_RATE_DESCRIPTION,
    displayType: DisplayType.BIG_NUMBER,
    widgetType: WidgetType.RELEASE,
    interval: '1h',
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
    layout: {x: 3, y: 3, w: 3, h: 1, minH: 1},
  },
  {
    id: 'releases-table',
    title: t('Releases'),
    displayType: DisplayType.TABLE,
    widgetType: WidgetType.RELEASE,
    interval: '1h',
    queries: [
      {
        name: '',
        fields: ['project', 'release', 'environment', 'crash_free_rate(session)'],
        aggregates: ['crash_free_rate(session)'],
        columns: ['project', 'release', 'environment'],
        fieldAliases: ['', t('Release'), t('Environment'), t('Crash Free Sessions')],
        conditions: '',
        orderby: '-release',
      },
    ],
    layout: {x: 0, y: 4, w: 3, h: 2, minH: 2},
  },
  {
    id: 'anr-rate-chart',
    title: t('ANR Rate'),
    description: ANR_RATE_DESCRIPTION,
    displayType: DisplayType.LINE,
    widgetType: WidgetType.RELEASE,
    interval: '1h',
    queries: [
      {
        name: '',
        fields: ['anr_rate()'],
        aggregates: ['anr_rate()'],
        columns: [],
        conditions: '',
        orderby: 'anr_rate()',
      },
    ],
    layout: {x: 3, y: 4, w: 3, h: 2, minH: 2},
  },
  {
    id: 'number-of-sessions',
    title: t('Number of Sessions'),
    displayType: DisplayType.AREA,
    widgetType: WidgetType.RELEASE,
    interval: '1h',
    limit: 5,
    queries: [
      {
        name: '',
        fields: ['session.status', 'sum(session)'],
        aggregates: ['sum(session)'],
        columns: ['session.status'],
        conditions: '',
        orderby: '-sum(session)',
      },
    ],
    layout: {x: 0, y: 6, w: 6, h: 2, minH: 2},
  },
  {
    id: 'number-of-errors',
    title: t('Number of Errors'),
    displayType: DisplayType.LINE,
    widgetType: WidgetType.ERRORS,
    interval: '1h',
    queries: [
      {
        name: '',
        fields: ['count()'],
        aggregates: ['count()'],
        columns: [],
        conditions: '',
        orderby: 'count()',
      },
    ],
    layout: {x: 0, y: 8, w: 6, h: 2, minH: 2},
  },
  {
    id: 'number-of-spans',
    title: t('Number of Spans'),
    displayType: DisplayType.LINE,
    widgetType: WidgetType.SPANS,
    interval: '1h',
    queries: [
      {
        name: '',
        fields: [`count(${SpanFields.SPAN_DURATION})`, 'failure_rate()'],
        aggregates: [`count(${SpanFields.SPAN_DURATION})`, 'failure_rate()'],
        columns: [],
        conditions: '',
        orderby: `count(${SpanFields.SPAN_DURATION})`,
      },
    ],
    layout: {x: 0, y: 10, w: 6, h: 2, minH: 2},
  },
  {
    id: 'issues-table',
    title: t('Issues'),
    displayType: DisplayType.TABLE,
    widgetType: WidgetType.ISSUE,
    interval: '1h',
    queries: [
      {
        name: '',
        fields: ['issue', 'title', 'isHandled', 'lastSeen', 'events', 'assignee'],
        aggregates: [],
        columns: ['issue', 'title', 'isHandled', 'lastSeen', 'events', 'assignee'],
        fieldAliases: [
          t('Issue ID'),
          t('Title'),
          t('Unhandled'),
          t('Last Seen'),
          t('Events'),
          t('Assignee'),
        ],
        conditions: '',
        orderby: 'date',
      },
    ],
    layout: {x: 0, y: 12, w: 6, h: 4, minH: 2},
  },
];

export const PROJECT_HEALTH_PREBUILT_CONFIG: PrebuiltDashboard = {
  dateCreated: '',
  filters: {},
  projects: [],
  title: DASHBOARD_TITLE,
  description: DASHBOARD_DESCRIPTION,
  widgets: WIDGETS,
};
