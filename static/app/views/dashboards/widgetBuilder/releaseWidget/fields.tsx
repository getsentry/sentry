import type {SelectValue} from '@sentry/scraps/select';

import {SessionStatus} from 'sentry/types/organization';
import type {SessionsMeta, SessionsOperation} from 'sentry/types/sessions';
import {defined} from 'sentry/utils/defined';
import type {FieldValue} from 'sentry/views/discover/table/types';
import {FieldValueKind} from 'sentry/views/discover/table/types';

import {SESSIONS_FIELDS, SESSIONS_OPERATIONS} from './sessionsFields';

enum SessionMetric {
  ANR_RATE = 'session.anr_rate',
  FOREGROUND_ANR_RATE = 'session.foreground_anr_rate',
  SESSION_COUNT = 'session.all',
  SESSION_DURATION = 'sentry.sessions.session.duration',
  SESSION_ERROR = 'sentry.sessions.session.error',
  SESSION_CRASH_FREE_RATE = 'session.crash_free_rate',
  USER_CRASH_FREE_RATE = 'session.crash_free_user_rate',
  SESSION_CRASH_RATE = 'session.crash_rate',
  USER_CRASH_RATE = 'session.crash_user_rate',
  USER = 'sentry.sessions.user',
  SESSION_HEALTHY = 'session.healthy',
  USER_HEALTHY = 'session.healthy_user',
  SESSION_ABNORMAL = 'session.abnormal',
  USER_ABNORMAL = 'session.abnormal_user',
  SESSION_CRASHED = 'session.crashed',
  USER_CRASHED = 'session.crashed_user',
  SESSION_ERRORED = 'session.errored',
  USER_ERRORED = 'session.errored_user',
  SESSION_UNHANDLED = 'session.unhandled',
  USER_UNHANDLED = 'session.unhandled_user',
  SESSION_UNHEALTHY = 'session.unhealthy',
  SESSION_ABNORMAL_RATE = 'session.abnormal_rate',
  USER_ABNORMAL_RATE = 'session.abnormal_user_rate',
  SESSION_ERRORED_RATE = 'session.errored_rate',
  USER_ERRORED_RATE = 'session.errored_user_rate',
  SESSION_UNHANDLED_RATE = 'session.unhandled_rate',
  USER_UNHANDLED_RATE = 'session.unhandled_user_rate',
}

export const DERIVED_STATUS_METRICS_PATTERN =
  /count_(abnormal|errored|crashed|unhandled|healthy)\((user|session)\)/;

export enum DerivedStatusFields {
  HEALTHY_SESSIONS = 'count_healthy(session)',
  HEALTHY_USERS = 'count_healthy(user)',
  ABNORMAL_SESSIONS = 'count_abnormal(session)',
  ABNORMAL_USERS = 'count_abnormal(user)',
  CRASHED_SESSIONS = 'count_crashed(session)',
  CRASHED_USERS = 'count_crashed(user)',
  ERRORED_SESSIONS = 'count_errored(session)',
  ERRORED_USERS = 'count_errored(user)',
  UNHANDLED_SESSIONS = 'count_unhandled(session)',
  UNHANDLED_USERS = 'count_unhandled(user)',
}

export const FIELD_TO_METRICS_EXPRESSION: Record<string, string> = {
  'foreground_anr_rate()': SessionMetric.FOREGROUND_ANR_RATE,
  'anr_rate()': SessionMetric.ANR_RATE,
  'count_healthy(session)': SessionMetric.SESSION_HEALTHY,
  'count_healthy(user)': SessionMetric.USER_HEALTHY,
  'count_abnormal(session)': SessionMetric.SESSION_ABNORMAL,
  'count_abnormal(user)': SessionMetric.USER_ABNORMAL,
  'count_crashed(session)': SessionMetric.SESSION_CRASHED,
  'count_crashed(user)': SessionMetric.USER_CRASHED,
  'count_errored(session)': SessionMetric.SESSION_ERRORED,
  'count_errored(user)': SessionMetric.USER_ERRORED,
  'count_unhandled(session)': SessionMetric.SESSION_UNHANDLED,
  'count_unhandled(user)': SessionMetric.USER_UNHANDLED,
  'count_unique(user)': `count_unique(${SessionMetric.USER})`,
  'sum(session)': SessionMetric.SESSION_COUNT,
  'crash_free_rate(session)': SessionMetric.SESSION_CRASH_FREE_RATE,
  'crash_free_rate(user)': SessionMetric.USER_CRASH_FREE_RATE,
  'crash_rate(session)': SessionMetric.SESSION_CRASH_RATE,
  'crash_rate(user)': SessionMetric.USER_CRASH_RATE,
  'unhealthy_rate(session)': SessionMetric.SESSION_UNHEALTHY,
  'abnormal_rate(session)': SessionMetric.SESSION_ABNORMAL_RATE,
  'abnormal_rate(user)': SessionMetric.USER_ABNORMAL_RATE,
  'errored_rate(session)': SessionMetric.SESSION_ERRORED_RATE,
  'errored_rate(user)': SessionMetric.USER_ERRORED_RATE,
  'unhandled_rate(session)': SessionMetric.SESSION_UNHANDLED_RATE,
  'unhandled_rate(user)': SessionMetric.USER_UNHANDLED_RATE,
};

export const METRICS_EXPRESSION_TO_FIELD = Object.fromEntries(
  Object.entries(FIELD_TO_METRICS_EXPRESSION).map(([field, expression]) => [
    expression,
    field,
  ])
);

export const DISABLED_SORT = [
  'count_errored(session)',
  'count_errored(user)',
  'count_healthy(session)',
  'count_healthy(user)',
  'session.status',
];

export const TAG_SORT_DENY_LIST = ['project', 'environment'];

export const SESSIONS_TAGS = ['environment', 'project', 'release', 'session.status'];
export const SESSIONS_FILTER_TAGS = ['environment', 'project', 'release'];
export const SESSION_STATUSES = Object.values(SessionStatus);

export function generateReleaseWidgetFieldOptions(
  fields: SessionsMeta[] = Object.values(SESSIONS_FIELDS),
  tagKeys?: string[]
) {
  const fieldOptions: Record<string, SelectValue<FieldValue>> = {};

  const operations = new Set<SessionsOperation>();
  const knownOperations = Object.keys(SESSIONS_OPERATIONS);

  fields
    .sort((a, b) => a.name.localeCompare(b.name))
    .forEach(field => {
      field.operations.forEach(operation => operations.add(operation));

      fieldOptions[`field:${field.name}`] = {
        label: field.name,
        value: {
          kind: FieldValueKind.METRICS,
          meta: {name: field.name, dataType: field.type},
        },
      };
    });

  Array.from(operations)
    .filter(operation => knownOperations.includes(operation))
    .sort((a, b) => a.localeCompare(b))
    .forEach(operation => {
      fieldOptions[`function:${operation}`] = {
        label: `${operation}(\u2026)`,
        value: {
          kind: FieldValueKind.FUNCTION,
          meta: {
            name: operation,
            parameters: SESSIONS_OPERATIONS[operation].parameters.map(param => param),
          },
        },
      };
    });

  if (defined(tagKeys)) {
    // Expose environment. session.status, project etc. as fields.
    tagKeys
      .sort((a, b) => a.localeCompare(b))
      .forEach(tag => {
        fieldOptions[`field:${tag}`] = {
          label: tag,
          value: {kind: FieldValueKind.FIELD, meta: {name: tag, dataType: 'string'}},
        };
      });
  }

  return fieldOptions;
}
