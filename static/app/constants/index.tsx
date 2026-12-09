/* global process */

import {t} from 'sentry/locale';
import type {DataCategoryInfo} from 'sentry/types/dataCategory';
import {DataCategory, DataCategoryExact} from 'sentry/types/dataCategory';
export {API_ACCESS_SCOPES, ALLOWED_SCOPES} from 'sentry/constants/scopes';
export {
  ORG_ROLES,
  type PermissionObj,
  SEER_SENTRY_APP_PERMISSION,
  SENTRY_APP_PERMISSIONS,
} from './permissions';

/**
 * Common constants here
 */

// This is the element id where we render our React application to
export const ROOT_ELEMENT = 'blk_router';

export const USING_CUSTOMER_DOMAIN =
  typeof window === 'undefined' ? false : Boolean(window?.__initialData?.customerDomain);

export const CUSTOMER_DOMAIN =
  typeof window === 'undefined'
    ? undefined
    : window?.__initialData?.customerDomain?.subdomain;

// Constant used for tracking referrer in session storage rather than
// ?referrer=foo get parameter:
export const CUSTOM_REFERRER_KEY = 'customReferrer';

// This is considered the "default" route/view that users should be taken
// to when the application does not have any further context
//
// e.g. loading app root or switching organization
export const DEFAULT_APP_ROUTE = USING_CUSTOMER_DOMAIN
  ? '/issues/'
  : '/organizations/:orgSlug/issues/';

export const RELEASE_ADOPTION_STAGES = ['low_adoption', 'adopted', 'replaced'];

export const DEFAULT_DEBOUNCE_DURATION = 300;

// sentry.io project ID for seer-agents.
export const SEER_AGENTS_PROJECT_ID = 6178942;

export const MAX_PICKABLE_DAYS = 90;

export const DEFAULT_STATS_PERIOD = '14d';

export const TAXONOMY_DEFAULT_QUERY = 'is:unresolved';

export const DEFAULT_RELATIVE_PERIODS = {
  '1h': t('Last hour'),
  '24h': t('Last 24 hours'),
  '7d': t('Last 7 days'),
  '14d': t('Last 14 days'),
  '30d': t('Last 30 days'),
  '90d': t('Last 90 days'),
};

const DEFAULT_STATS_INFO = {
  showExternalStats: false,
  showInternalStats: true,
  yAxisMinInterval: 10,
};
const GIGABYTE = 10 ** 9;
const KILOBYTE = 10 ** 3;
const MILLISECONDS_IN_HOUR = 3_600_000;

/**
 * Default formatting configuration for count-based categories.
 * Most categories use this configuration.
 */
const DEFAULT_COUNT_FORMATTING = {
  unitType: 'count' as const,
  reservedMultiplier: 1,
  bigNumUnit: 0 as const,
  priceFormatting: {minFractionDigits: 5, maxFractionDigits: 7},
  projectedAbbreviated: true,
};

/**
 * Formatting configuration for byte-based categories (attachments, logs).
 * Reserved values are in GB, raw values are in bytes.
 */
const BYTES_FORMATTING = {
  unitType: 'bytes' as const,
  reservedMultiplier: GIGABYTE,
  bigNumUnit: 1 as const,
  priceFormatting: {minFractionDigits: 2, maxFractionDigits: 2},
  projectedAbbreviated: true,
};

/**
 * Formatting configuration for duration-based categories (continuous profiling).
 * Reserved values are in hours, raw values are in milliseconds.
 */
const DURATION_HOURS_FORMATTING = {
  unitType: 'durationHours' as const,
  reservedMultiplier: MILLISECONDS_IN_HOUR,
  bigNumUnit: 0 as const,
  priceFormatting: {minFractionDigits: 5, maxFractionDigits: 7},
  projectedAbbreviated: true,
};

// https://github.com/getsentry/relay/blob/master/relay-base-schema/src/data_category.rs
export const DATA_CATEGORY_INFO = {
  [DataCategoryExact.ERROR]: {
    name: DataCategoryExact.ERROR,
    plural: DataCategory.ERRORS,
    singular: 'error',
    displayName: 'error',
    titleName: t('Errors'),
    productName: t('Error Monitoring'),
    uid: 1,
    isBilledCategory: true,
    docsUrl: 'https://docs.sentry.io/product/sentry-basics/',
    statsInfo: {...DEFAULT_STATS_INFO, showExternalStats: true},
    formatting: DEFAULT_COUNT_FORMATTING,
  },
  [DataCategoryExact.TRANSACTION]: {
    name: DataCategoryExact.TRANSACTION,
    plural: DataCategory.TRANSACTIONS,
    singular: 'transaction',
    displayName: 'transaction',
    titleName: t('Transactions'),
    productName: t('Performance Monitoring'),
    uid: 2,
    isBilledCategory: true,
    docsUrl: 'https://docs.sentry.io/product/performance/',
    statsInfo: {...DEFAULT_STATS_INFO, showExternalStats: true},
    formatting: DEFAULT_COUNT_FORMATTING,
  },
  [DataCategoryExact.ATTACHMENT]: {
    name: DataCategoryExact.ATTACHMENT,
    plural: DataCategory.ATTACHMENTS,
    singular: 'attachment',
    displayName: 'attachment',
    titleName: t('Attachments'),
    productName: t('Attachments'),
    uid: 4,
    isBilledCategory: true,
    docsUrl: 'https://docs.sentry.io/product/accounts/quotas/manage-attachments-quota/',
    statsInfo: {
      ...DEFAULT_STATS_INFO,
      showExternalStats: true,
      yAxisMinInterval: 0.5 * GIGABYTE,
    },
    formatting: {...BYTES_FORMATTING, projectedAbbreviated: false},
  },
  [DataCategoryExact.PROFILE]: {
    name: DataCategoryExact.PROFILE,
    plural: DataCategory.PROFILES,
    singular: 'profile',
    displayName: 'profile',
    titleName: t('Profiles'),
    productName: t('Continuous Profiling'),
    uid: 6,
    isBilledCategory: false,
    docsUrl: 'https://docs.sentry.io/product/profiling/',
    statsInfo: {...DEFAULT_STATS_INFO, showExternalStats: true},
    formatting: DEFAULT_COUNT_FORMATTING,
  },
  [DataCategoryExact.PROFILE_INDEXED]: {
    name: DataCategoryExact.PROFILE_INDEXED,
    plural: DataCategory.PROFILES_INDEXED,
    singular: 'profileIndexed',
    displayName: 'indexed profile',
    titleName: t('Indexed Profiles'),
    productName: t('Continuous Profiling'),
    uid: 11,
    isBilledCategory: false,
    statsInfo: DEFAULT_STATS_INFO,
    formatting: DEFAULT_COUNT_FORMATTING,
  },
  [DataCategoryExact.REPLAY]: {
    name: DataCategoryExact.REPLAY,
    plural: DataCategory.REPLAYS,
    singular: 'replay',
    displayName: 'replay',
    titleName: t('Session Replays'),
    productName: t('Session Replay'),
    uid: 7,
    isBilledCategory: true,
    docsUrl: 'https://docs.sentry.io/product/session-replay/',
    statsInfo: {...DEFAULT_STATS_INFO, showExternalStats: true},
    formatting: DEFAULT_COUNT_FORMATTING,
  },
  [DataCategoryExact.USER_REPORT_V2]: {
    name: DataCategoryExact.USER_REPORT_V2,
    plural: DataCategory.USER_REPORT_V2,
    singular: 'feedback',
    displayName: 'feedback',
    titleName: t('Feedback'),
    productName: t('Feedback'),
    uid: 14,
    isBilledCategory: false,
    docsUrl: 'https://docs.sentry.io/product/user-feedback/',
    statsInfo: {...DEFAULT_STATS_INFO, showExternalStats: true},
    formatting: DEFAULT_COUNT_FORMATTING,
  },
  [DataCategoryExact.TRANSACTION_PROCESSED]: {
    name: DataCategoryExact.TRANSACTION_PROCESSED,
    plural: DataCategory.TRANSACTIONS_PROCESSED,
    singular: 'transactionProcessed',
    displayName: 'transaction',
    titleName: t('Transactions'),
    productName: t('Performance Monitoring'),
    uid: 8,
    isBilledCategory: false,
    statsInfo: {...DEFAULT_STATS_INFO, showInternalStats: false},
    formatting: DEFAULT_COUNT_FORMATTING,
  },
  [DataCategoryExact.TRANSACTION_INDEXED]: {
    name: DataCategoryExact.TRANSACTION_INDEXED,
    plural: DataCategory.TRANSACTIONS_INDEXED,
    singular: 'transactionIndexed',
    displayName: 'indexed transaction',
    titleName: t('Indexed Transactions'),
    productName: t('Performance Monitoring'),
    uid: 9,
    isBilledCategory: false,
    statsInfo: DEFAULT_STATS_INFO,
    formatting: DEFAULT_COUNT_FORMATTING,
  },
  [DataCategoryExact.MONITOR]: {
    name: DataCategoryExact.MONITOR,
    plural: DataCategory.MONITOR,
    singular: 'monitor',
    displayName: 'cron check-in',
    titleName: t('Cron Check-Ins'),
    productName: t('Cron Monitoring'),
    uid: 10,
    isBilledCategory: false,
    statsInfo: {...DEFAULT_STATS_INFO, showExternalStats: true},
    formatting: DEFAULT_COUNT_FORMATTING,
  },
  [DataCategoryExact.SPAN]: {
    name: DataCategoryExact.SPAN,
    plural: DataCategory.SPANS,
    singular: 'span',
    displayName: 'span',
    titleName: t('Spans'), // TODO(DS Spans): Update name
    productName: t('Tracing'),
    uid: 12,
    isBilledCategory: true,
    docsUrl: 'https://docs.sentry.io/product/performance/',
    statsInfo: {...DEFAULT_STATS_INFO, showExternalStats: true},
    formatting: DEFAULT_COUNT_FORMATTING,
  },
  [DataCategoryExact.MONITOR_SEAT]: {
    name: DataCategoryExact.MONITOR_SEAT,
    plural: DataCategory.MONITOR_SEATS,
    singular: 'monitorSeat',
    displayName: 'cron monitor',
    titleName: t('Cron Monitors'),
    productName: t('Cron Monitoring'),
    uid: 13,
    isBilledCategory: true,
    docsUrl: 'https://docs.sentry.io/product/crons/',
    statsInfo: {...DEFAULT_STATS_INFO, showInternalStats: false},
    formatting: DEFAULT_COUNT_FORMATTING,
  },
  [DataCategoryExact.SPAN_INDEXED]: {
    name: DataCategoryExact.SPAN_INDEXED,
    plural: DataCategory.SPANS_INDEXED,
    singular: 'spanIndexed',
    displayName: 'stored span',
    titleName: t('Stored Spans'),
    productName: t('Tracing'),
    uid: 16,
    isBilledCategory: false,
    docsUrl: 'https://docs.sentry.io/product/performance/',
    statsInfo: DEFAULT_STATS_INFO,
    formatting: DEFAULT_COUNT_FORMATTING,
  },
  [DataCategoryExact.PROFILE_DURATION]: {
    name: DataCategoryExact.PROFILE_DURATION,
    plural: DataCategory.PROFILE_DURATION,
    singular: 'profileDuration',
    displayName: 'continuous profile hour',
    titleName: t('Continuous Profile Hours'),
    productName: t('Continuous Profiling'),
    uid: 17,
    isBilledCategory: true,
    docsUrl:
      'https://docs.sentry.io/product/profiling/getting-started/#continuous-profiling',
    statsInfo: {...DEFAULT_STATS_INFO, showExternalStats: true},
    formatting: DURATION_HOURS_FORMATTING,
  },
  [DataCategoryExact.PROFILE_CHUNK]: {
    name: DataCategoryExact.PROFILE_CHUNK,
    plural: DataCategory.PROFILE_CHUNKS,
    singular: 'profileChunk',
    displayName: 'profile chunk',
    titleName: t('Profile Chunks'),
    productName: t('Continuous Profiling'),
    uid: 18,
    isBilledCategory: false,
    statsInfo: DEFAULT_STATS_INFO,
    formatting: DEFAULT_COUNT_FORMATTING,
  },
  [DataCategoryExact.PROFILE_DURATION_UI]: {
    name: DataCategoryExact.PROFILE_DURATION_UI,
    plural: DataCategory.PROFILE_DURATION_UI,
    singular: 'profileDurationUI',
    displayName: 'UI profile hour',
    titleName: t('UI Profile Hours'),
    productName: t('UI Profiling'),
    uid: 25,
    isBilledCategory: true,
    docsUrl: 'https://docs.sentry.io/product/profiling/getting-started/#ui-profiling',
    statsInfo: {...DEFAULT_STATS_INFO, showExternalStats: true},
    formatting: DURATION_HOURS_FORMATTING,
  },
  [DataCategoryExact.PROFILE_CHUNK_UI]: {
    name: DataCategoryExact.PROFILE_CHUNK_UI,
    plural: DataCategory.PROFILE_CHUNKS_UI,
    singular: 'profileChunkUI',
    displayName: 'UI profile chunk',
    titleName: t('UI Profile Chunks'),
    productName: t('UI Profiling'),
    uid: 26,
    isBilledCategory: false,
    statsInfo: DEFAULT_STATS_INFO,
    formatting: DEFAULT_COUNT_FORMATTING,
  },

  [DataCategoryExact.UPTIME]: {
    name: DataCategoryExact.UPTIME,
    plural: DataCategory.UPTIME,
    singular: 'uptime',
    displayName: 'uptime monitor',
    titleName: t('Uptime Monitors'),
    productName: t('Uptime Monitoring'),
    uid: 21,
    isBilledCategory: true,
    docsUrl: 'https://docs.sentry.io/product/alerts/uptime-monitoring/',
    statsInfo: {...DEFAULT_STATS_INFO, showInternalStats: false},
    formatting: DEFAULT_COUNT_FORMATTING,
  },
  [DataCategoryExact.LOG_ITEM]: {
    name: DataCategoryExact.LOG_ITEM,
    plural: DataCategory.LOG_ITEM,
    singular: 'logItem',
    displayName: 'log',
    titleName: t('Log Counts'), // Only currently visible internally, this name should change if we expose this to users.
    productName: t('Logging'),
    uid: 23,
    isBilledCategory: false,
    statsInfo: {...DEFAULT_STATS_INFO, showExternalStats: true},
    formatting: DEFAULT_COUNT_FORMATTING,
  },
  [DataCategoryExact.LOG_BYTE]: {
    name: DataCategoryExact.LOG_BYTE,
    plural: DataCategory.LOG_BYTE,
    singular: 'logByte',
    displayName: 'log byte',
    titleName: t('Logs'),
    productName: t('Logging'),
    uid: 24,
    isBilledCategory: true,
    docsUrl: 'https://docs.sentry.io/product/logs/getting-started/',
    statsInfo: {
      ...DEFAULT_STATS_INFO,
      showExternalStats: true,
      yAxisMinInterval: 1 * KILOBYTE,
    },
    formatting: BYTES_FORMATTING,
  },
  [DataCategoryExact.SEER_AUTOFIX]: {
    name: DataCategoryExact.SEER_AUTOFIX,
    plural: DataCategory.SEER_AUTOFIX,
    singular: 'seerAutofix',
    displayName: 'issue fix',
    titleName: t('Issue Fixes'),
    productName: t('Seer'),
    uid: 27,
    isBilledCategory: true,
    statsInfo: {...DEFAULT_STATS_INFO, showExternalStats: true},
    formatting: DEFAULT_COUNT_FORMATTING,
  },
  [DataCategoryExact.SEER_SCANNER]: {
    name: DataCategoryExact.SEER_SCANNER,
    plural: DataCategory.SEER_SCANNER,
    singular: 'seerScanner',
    displayName: 'issue scan',
    titleName: t('Issue Scans'),
    productName: t('Seer'),
    uid: 28,
    isBilledCategory: true,
    statsInfo: {...DEFAULT_STATS_INFO, showExternalStats: true},
    formatting: DEFAULT_COUNT_FORMATTING,
  },
  [DataCategoryExact.TRACE_METRIC]: {
    name: DataCategoryExact.TRACE_METRIC,
    plural: DataCategory.TRACE_METRICS,
    singular: 'applicationMetric',
    displayName: 'application metric',
    titleName: t('Application Metric Counts'), // Only currently visible internally, this name should change if we expose this to users.
    productName: t('Application Metrics'),
    uid: 33,
    isBilledCategory: false,
    statsInfo: {...DEFAULT_STATS_INFO, showExternalStats: true},
    formatting: DEFAULT_COUNT_FORMATTING,
  },
  [DataCategoryExact.TRACE_METRIC_BYTE]: {
    name: DataCategoryExact.TRACE_METRIC_BYTE,
    plural: DataCategory.TRACE_METRIC_BYTE,
    singular: 'applicationMetricByte',
    displayName: 'application metric byte',
    titleName: t('Application Metrics'),
    productName: t('Application Metrics'),
    uid: 37,
    isBilledCategory: true,
    statsInfo: {
      ...DEFAULT_STATS_INFO,
      showExternalStats: true,
      yAxisMinInterval: 1 * KILOBYTE,
    },
    formatting: BYTES_FORMATTING,
  },
  [DataCategoryExact.SEER_USER]: {
    name: DataCategoryExact.SEER_USER,
    plural: DataCategory.SEER_USER,
    singular: 'seerUser',
    displayName: 'active contributor',
    titleName: t('Active Contributors'),
    productName: t('Seer'),
    uid: 34,
    isBilledCategory: true,
    statsInfo: {
      ...DEFAULT_STATS_INFO,
      showExternalStats: false, // TODO(seer): add external stats when ready
    },
    getProductLink: organization => `/settings/${organization.slug}/seer/`,
    formatting: DEFAULT_COUNT_FORMATTING,
  },
  [DataCategoryExact.SIZE_ANALYSIS]: {
    name: DataCategoryExact.SIZE_ANALYSIS,
    plural: DataCategory.SIZE_ANALYSIS,
    singular: 'sizeAnalysis',
    displayName: 'size analysis build',
    titleName: t('Size Analysis Builds'),
    productName: t('Size Analysis Build'),
    uid: 35,
    isBilledCategory: true,
    statsInfo: {...DEFAULT_STATS_INFO, showExternalStats: true},
    formatting: DEFAULT_COUNT_FORMATTING,
  },
  [DataCategoryExact.INSTALLABLE_BUILD]: {
    name: DataCategoryExact.INSTALLABLE_BUILD,
    plural: DataCategory.INSTALLABLE_BUILD,
    singular: 'installableBuild',
    displayName: 'build distribution',
    titleName: t('Build Distributions'),
    productName: t('Build Distribution'),
    uid: 36,
    isBilledCategory: false,
    statsInfo: {...DEFAULT_STATS_INFO, showExternalStats: true},
    formatting: DEFAULT_COUNT_FORMATTING,
  },
} as const satisfies Record<DataCategoryExact, DataCategoryInfo>;

// SmartSearchBar settings
export const MAX_AUTOCOMPLETE_RECENT_SEARCHES = 3;

export const DEFAULT_PER_PAGE = 50;

// Webpack configures DEPLOY_PREVIEW_CONFIG for deploy preview builds.
export const DEPLOY_PREVIEW_CONFIG = process.env.DEPLOY_PREVIEW_CONFIG as unknown as
  | undefined
  | false
  | {branch: string; commitSha: string; githubOrg: string; githubRepo: string};

// Webpack configures EXPERIMENTAL_SPA.
export const EXPERIMENTAL_SPA = process.env.EXPERIMENTAL_SPA as unknown as
  | undefined
  | boolean;

// so we don't use filtered values in certain display contexts
// TODO(kmclb): once relay is doing the scrubbing, the masking value will be dynamic,
// so this will have to change
export const FILTER_MASK = '[Filtered]';

// Keep in sync with RESERVED_PROJECT_SLUGS in src/sentry/constants.py
export const RESERVED_PROJECT_SLUGS: ReadonlySet<string> = new Set([
  '$all',
  'api-keys',
  'audit-log',
  'auth',
  'members',
  'projects',
  'rate-limits',
  'repos',
  'settings',
  'teams',
  'billing',
  'payments',
  'legal',
  'subscription',
  'support',
  'integrations',
  'developer-settings',
  'usage',
]);

export const CONFIG_DOCS_URL = 'https://develop.sentry.dev/config/';
export const DISCOVER2_DOCS_URL = 'https://docs.sentry.io/product/discover-queries/';
export const SPAN_PROPS_DOCS_URL =
  'https://docs.sentry.io/concepts/search/searchable-properties/spans/';

export {IS_ACCEPTANCE_TEST, NODE_ENV} from './env';
export const USE_TANSTACK_DEVTOOL = process.env.USE_TANSTACK_DEVTOOL;
