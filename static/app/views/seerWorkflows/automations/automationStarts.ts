import {z} from 'zod';

import {t} from 'sentry/locale';
import {unreachable} from 'sentry/utils/unreachable';
import type {
  SeerWorkflowConfigResponse,
  WorkflowStrategy,
} from 'sentry/views/seerWorkflows/types';

import {ISSUE_TRIGGERS} from './issueTriggers';
import {isValidCrontab} from './scheduleField';

/**
 * The most schedules one automation can run on. The backend supports storing
 * multiple crons but we simplify to 1 cron per config for now.
 */
const MAX_SCHEDULES = 1;

export const startsSchema = z.discriminatedUnion('on', [
  z.object({
    on: z.literal('schedule'),
    crontabs: z
      .array(
        z
          .string()
          .trim()
          .max(64, t('A crontab schedule can be at most 64 characters.'))
          .refine(isValidCrontab, {
            message: t('Enter a valid crontab schedule, e.g. 0 0 * * *'),
          })
      )
      .min(1)
      .max(MAX_SCHEDULES),
    /**
     * IANA name that every schedule is evaluated in
     */
    timezone: z.string(),
    /**
     * Empty means all environments
     */
    environment: z.string(),
  }),
  z.object({
    on: z.literal('trigger'),
    triggers: z.array(z.enum(ISSUE_TRIGGERS)).min(1, t('Choose at least one trigger.')),
  }),
]);

/**
 * How an automation starts. Add a new way to start as a variant of this union; the
 * tables and switches over `on` then fail to compile until they handle it.
 */
export type Starts = z.infer<typeof startsSchema>;

type StartKind = Starts['on'];

export const START_KINDS = ['schedule', 'trigger'] as const satisfies StartKind[];

export const START_LABELS: Record<StartKind, string> = {
  schedule: t('On a schedule'),
  trigger: t('On a trigger'),
};

export const START_STRATEGIES = {
  schedule: 'scheduled_investigation',
  trigger: 'triggered_investigation',
} as const satisfies Record<StartKind, WorkflowStrategy>;

// Triggers can't cover every project until all-project detectors roll out
export const START_COVERS_ALL_PROJECTS: Record<StartKind, boolean> = {
  schedule: true,
  trigger: false,
};

export const DEFAULT_STARTS: {[Kind in StartKind]: Extract<Starts, {on: Kind}>} = {
  // Every day at midnight
  schedule: {on: 'schedule', crontabs: ['0 0 * * *'], timezone: 'UTC', environment: ''},
  trigger: {on: 'trigger', triggers: ['issue.created']},
};

/**
 * How a saved automation starts. The form has one timezone for every crontab, so it
 * uses the first schedule's.
 */
export function getSavedStarts(config: SeerWorkflowConfigResponse): Starts {
  if (config.strategy === START_STRATEGIES.trigger) {
    return {on: 'trigger', triggers: config.triggers ?? []};
  }
  const cronSchedules = config.cronSchedules ?? [];
  const [first] = cronSchedules;
  const environment = config.environments[0] ?? '';
  if (!first) {
    return {...DEFAULT_STARTS.schedule, environment};
  }
  return {
    on: 'schedule',
    crontabs: cronSchedules.slice(0, MAX_SCHEDULES).map(schedule => schedule.crontab),
    timezone: first.timezone,
    environment,
  };
}

export function getScheduleFields(
  starts: Extract<Starts, {on: 'schedule'}>,
  projectIds: number[]
) {
  return {
    cronSchedules: starts.crontabs.map(crontab => ({crontab, timezone: starts.timezone})),
    environments: starts.environment ? [starts.environment] : [],
    projectIds,
  };
}

export function getTriggerFields(
  starts: Extract<Starts, {on: 'trigger'}>,
  projectIds: number[]
) {
  return {triggers: starts.triggers, allIssuesMonitorProjectIds: projectIds};
}

/**
 * The fields of a save request that depend on how the automation starts
 */
export function getStartFields(starts: Starts, projectIds: number[]) {
  switch (starts.on) {
    case 'schedule':
      return getScheduleFields(starts, projectIds);
    case 'trigger':
      return getTriggerFields(starts, projectIds);
    default:
      return unreachable(starts);
  }
}
