import {t} from 'sentry/locale';
import type {SpanProperty} from 'sentry/views/insights/types';
import {ModuleName} from 'sentry/views/insights/types';

import type {ValidSort} from './mobileOverviewTable';

export const MOBILE_LANDING_SUB_PATH = 'mobile';
export const MOBILE_LANDING_TITLE = t('Mobile');
export const MOBILE_SIDEBAR_LABEL = t('Mobile');

export const OVERVIEW_PAGE_ALLOWED_OPS = [
  'ui.action.swipe',
  'ui.action.scroll',
  'ui.action.click',
  'ui.action',
  'ui.load',
  'app.lifecycle',
];

export const MODULES = [ModuleName.MOBILE_VITALS, ModuleName.HTTP, ModuleName.SESSIONS];

export const DEFAULT_SORT: ValidSort = {
  field: 'sum(span.duration)' satisfies SpanProperty,
  kind: 'desc',
};
