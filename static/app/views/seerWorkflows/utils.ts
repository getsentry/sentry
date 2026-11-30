import moment from 'moment-timezone';

import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';
import {useOrganization} from 'sentry/utils/useOrganization';

/**
 * How often automation data refetches on its own while the tab is visible
 */
export const AUTO_REFRESH_INTERVAL = 30_000;

/**
 * Query options a caller can override on the shared automation data hooks
 */
export type AutomationQueryOptions = {
  refetchInterval?: number | false;
  refetchOnWindowFocus?: boolean;
  retry?: boolean | number;
  staleTime?: number;
};

export function getAutomationsPath(organizationSlug: string) {
  return normalizeUrl(`/organizations/${organizationSlug}/seer/automations/`);
}

export function getAutomationRunsPath(organizationSlug: string) {
  return normalizeUrl(`/organizations/${organizationSlug}/seer/automations/runs/`);
}

export function getAutomationCreatePath(organizationSlug: string) {
  return normalizeUrl(`/organizations/${organizationSlug}/seer/automations/new/`);
}

export function getAutomationDetailPath(organizationSlug: string, automationId: string) {
  return normalizeUrl(
    `/organizations/${organizationSlug}/seer/automations/${encodeURIComponent(automationId)}/`
  );
}

export function useAutomationsEnabled() {
  const organization = useOrganization({allowNull: true});
  return !!organization?.features.includes('seer-automations');
}

const MONTH_NAMES = [
  'jan',
  'feb',
  'mar',
  'apr',
  'may',
  'jun',
  'jul',
  'aug',
  'sep',
  'oct',
  'nov',
  'dec',
];
const DAY_NAMES = ['sun', 'mon', 'tue', 'wed', 'thu', 'fri', 'sat'];

/**
 * How far ahead to look for a firing. Covers schedules that only fire on a leap day.
 */
const MAX_DAYS_AHEAD = 366 * 5;

/**
 * Reads one value of a crontab field, e.g. `5` or `mon`
 */
function parseValue(value: string, names: string[], namesStartAt: number) {
  const nameIndex = names.indexOf(value.toLowerCase());
  if (nameIndex !== -1) {
    return nameIndex + namesStartAt;
  }
  return /^\d+$/.test(value) ? Number(value) : NaN;
}

/**
 * Expands one crontab field, e.g. `1-5`, `*\/15` or `0,30`, into the values it
 * matches. Returns null when the field can't be read.
 */
function parseField(
  field: string,
  min: number,
  max: number,
  names: string[] = [],
  namesStartAt = 0
): number[] | null {
  const values = new Set<number>();
  for (const part of field.split(',')) {
    const [range = '', stepText, ...rest] = part.split('/');
    const step = stepText === undefined ? 1 : Number(stepText);
    if (rest.length > 0 || !Number.isInteger(step) || step < 1) {
      return null;
    }

    let start: number;
    let end: number;
    if (range === '*') {
      start = min;
      end = max;
    } else if (range.includes('-')) {
      const [from = '', to = ''] = range.split('-');
      start = parseValue(from, names, namesStartAt);
      end = parseValue(to, names, namesStartAt);
    } else {
      start = parseValue(range, names, namesStartAt);
      // A single value with a step runs to the end of the range, e.g. `5/15`
      end = stepText === undefined ? start : max;
    }
    if (Number.isNaN(start) || Number.isNaN(end) || start < min || end > max) {
      return null;
    }
    for (let value = start; value <= end; value += step) {
      values.add(value);
    }
  }
  return [...values].sort((a, b) => a - b);
}

/**
 * Reads a five field crontab expression. Returns null when it can't be read.
 */
function parseCrontab(crontab: string) {
  const fields = crontab.trim().split(/\s+/);
  if (fields.length !== 5) {
    return null;
  }
  const [minute = '', hour = '', dayOfMonth = '', month = '', dayOfWeek = ''] = fields;
  const minutes = parseField(minute, 0, 59);
  const hours = parseField(hour, 0, 23);
  const daysOfMonth = parseField(dayOfMonth, 1, 31);
  const months = parseField(month, 1, 12, MONTH_NAMES, 1);
  // Sunday can be written as 0 or 7
  const daysOfWeek = parseField(dayOfWeek, 0, 7, DAY_NAMES)?.map(day => day % 7);
  if (!minutes || !hours || !daysOfMonth || !months || !daysOfWeek) {
    return null;
  }
  return {
    minutes,
    hours,
    daysOfMonth,
    months,
    daysOfWeek,
    // When both day fields are restricted, a day matching either one fires
    matchesEitherDay: !dayOfMonth.startsWith('*') && !dayOfWeek.startsWith('*'),
    // Schedule should still fire on a day when daylight saving skips its time.
    firesAtClockChange: !minute.startsWith('*') && !hour.startsWith('*'),
  };
}

/**
 * The next time after `now` that a crontab fires when evaluated in the given IANA
 * timezone. Returns undefined when either can't be read or the crontab never fires.
 */
export function getNextCronFiring(
  crontab: string,
  timezone: string,
  now: Date
): Date | undefined {
  const parsed = parseCrontab(crontab);
  const zone = moment.tz.zone(timezone);
  if (!parsed || !zone) {
    return undefined;
  }

  const today = moment.tz(now, timezone).startOf('day');
  for (let daysAhead = 0; daysAhead <= MAX_DAYS_AHEAD; daysAhead++) {
    const day = today.clone().add(daysAhead, 'days');
    const matchesDayOfMonth = parsed.daysOfMonth.includes(day.date());
    const matchesDayOfWeek = parsed.daysOfWeek.includes(day.day());
    const matchesDay = parsed.matchesEitherDay
      ? matchesDayOfMonth || matchesDayOfWeek
      : matchesDayOfMonth && matchesDayOfWeek;
    if (!parsed.months.includes(day.month() + 1) || !matchesDay) {
      continue;
    }

    for (const hour of parsed.hours) {
      for (const minute of parsed.minutes) {
        const firing = moment.tz(
          {year: day.year(), month: day.month(), date: day.date(), hour, minute},
          timezone
        );
        let firingTime: number | undefined = firing.valueOf();
        // A time skipped by daylight saving does not exist on this day. Moment
        // returns a later time instead, e.g. 03:30 when asked for 02:30, so a
        // different hour or minute means the time was skipped
        if (firing.hour() !== hour || firing.minute() !== minute) {
          // It fires at the moment the clocks change, e.g. 02:30 fires at 03:00
          firingTime = parsed.firesAtClockChange
            ? zone.untils.findLast(until => until <= firing.valueOf())
            : undefined;
        }
        if (firingTime !== undefined && firingTime > now.getTime()) {
          return new Date(firingTime);
        }
      }
    }
  }
  return undefined;
}

/**
 * The closest upcoming firing across several crontabs, all evaluated in the same
 * timezone. A missing timezone means UTC. The result is an absolute time (UTC).
 * Undefined when there are no crontabs or none will fire.
 */
export function getNextCronFiringBulk(
  crontabs?: string[],
  timezone = 'UTC'
): Date | undefined {
  const now = new Date();
  const firings = (crontabs ?? [])
    .map(crontab => getNextCronFiring(crontab, timezone, now))
    .filter(firing => firing !== undefined);
  return firings.length > 0
    ? new Date(Math.min(...firings.map(firing => firing.getTime())))
    : undefined;
}
