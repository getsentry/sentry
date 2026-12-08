import {t} from 'sentry/locale';
import {
  DisplayType,
  WidgetType,
  type LinkedDashboard,
} from 'sentry/views/dashboards/types';
import type {
  PrebuiltDashboard,
  PrebuiltWidget,
} from 'sentry/views/dashboards/utils/prebuiltConfigs';
import {SpanFields} from 'sentry/views/insights/types';

import {DASHBOARD_DESCRIPTION, DASHBOARD_TITLE} from './settings';

const SPAN_COUNT = `count(${SpanFields.SPAN_DURATION})`;

const PROJECT_HEALTH_LINK: LinkedDashboard = {
  dashboardId: '-1',
  field: 'project',
  staticDashboardId: 31,
};

const WIDGETS: PrebuiltWidget[] = [
  {
    id: 'errors-table',
    title: t('Errors'),
    displayType: DisplayType.TABLE,
    widgetType: WidgetType.ERRORS,
    interval: '1h',
    queries: [
      {
        name: '',
        fields: ['project', 'count()', 'count_unique(user)'],
        aggregates: ['count()', 'count_unique(user)'],
        columns: ['project'],
        fieldAliases: [t('Projects'), t('Events'), t('Users')],
        linkedDashboards: [PROJECT_HEALTH_LINK],
        conditions: '',
        orderby: '-count()',
      },
    ],
    layout: {x: 0, y: 0, w: 3, h: 3, minH: 2},
  },
  {
    id: 'errors-by-project',
    title: t('Errors by Project'),
    displayType: DisplayType.BAR,
    widgetType: WidgetType.ERRORS,
    interval: '1h',
    limit: 10,
    legendType: 'breakdown',
    queries: [
      {
        name: '',
        fields: ['project', 'count()'],
        aggregates: ['count()'],
        columns: ['project'],
        conditions: '',
        orderby: '-count()',
      },
    ],
    layout: {x: 3, y: 0, w: 3, h: 3, minH: 2},
  },
  {
    id: 'spans-table',
    title: t('Spans'),
    displayType: DisplayType.TABLE,
    widgetType: WidgetType.SPANS,
    interval: '1h',
    queries: [
      {
        name: '',
        fields: ['project', SPAN_COUNT, 'failure_rate()'],
        aggregates: [SPAN_COUNT, 'failure_rate()'],
        columns: ['project'],
        fieldAliases: [t('Projects'), t('Spans'), t('Failure Rate')],
        linkedDashboards: [PROJECT_HEALTH_LINK],
        conditions: '',
        orderby: `-${SPAN_COUNT}`,
      },
    ],
    layout: {x: 0, y: 3, w: 3, h: 3, minH: 2},
  },
  {
    id: 'spans-by-project',
    title: t('Spans by Project'),
    displayType: DisplayType.BAR,
    widgetType: WidgetType.SPANS,
    interval: '1h',
    limit: 10,
    legendType: 'breakdown',
    queries: [
      {
        name: '',
        fields: ['project', SPAN_COUNT],
        aggregates: [SPAN_COUNT],
        columns: ['project'],
        conditions: '',
        orderby: `-${SPAN_COUNT}`,
      },
    ],
    layout: {x: 3, y: 3, w: 3, h: 3, minH: 2},
  },
  {
    id: 'sessions-table',
    title: t('Sessions'),
    displayType: DisplayType.TABLE,
    widgetType: WidgetType.RELEASE,
    interval: '1h',
    queries: [
      {
        name: '',
        fields: ['project', 'crash_free_rate(session)'],
        aggregates: ['crash_free_rate(session)'],
        columns: ['project'],
        fieldAliases: [t('Projects'), t('Crash Free Rate')],
        linkedDashboards: [PROJECT_HEALTH_LINK],
        conditions: '',
        orderby: 'crash_free_rate(session)',
      },
    ],
    layout: {x: 0, y: 6, w: 3, h: 3, minH: 2},
  },
  {
    id: 'crash-free-rate-by-project',
    title: t('Crash Free Rate by Project'),
    displayType: DisplayType.LINE,
    widgetType: WidgetType.RELEASE,
    interval: '1h',
    limit: 5,
    legendType: 'breakdown',
    queries: [
      {
        name: '',
        fields: ['project', 'crash_free_rate(session)'],
        aggregates: ['crash_free_rate(session)'],
        columns: ['project'],
        conditions: '',
        orderby: 'crash_free_rate(session)',
      },
    ],
    layout: {x: 3, y: 6, w: 3, h: 3, minH: 2},
  },
];

export const PROJECTS_OVERVIEW_PREBUILT_CONFIG: PrebuiltDashboard = {
  dateCreated: '',
  filters: {},
  projects: [],
  title: DASHBOARD_TITLE,
  description: DASHBOARD_DESCRIPTION,
  widgets: WIDGETS,
};
