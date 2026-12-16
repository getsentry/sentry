interface TimeOfDay {
  hour: number;
  minute: number;
}

export type Schedule =
  | {kind: 'hourly'; minute: number}
  | ({kind: 'daily'} & TimeOfDay)
  | ({kind: 'weekly'; weekdays: number[]} & TimeOfDay)
  | ({dayOfMonth: number; kind: 'monthly'} & TimeOfDay)
  | {crontab: string; kind: 'custom'};

export type ScheduleKind = Schedule['kind'];

function parseNumber(field: string | undefined, min: number, max: number) {
  if (!field || !/^\d{1,2}$/.test(field)) {
    return null;
  }
  const value = Number(field);
  return value >= min && value <= max ? value : null;
}

// Reads lists and ranges, e.g. 1-5 or 1,3,5, with Sunday as 0 or 7
function parseWeekdays(field: string | undefined) {
  const weekdays = new Set<number>();
  for (const part of field?.split(',') ?? []) {
    const [startField, endField, ...rest] = part.split('-');
    const start = parseNumber(startField, 0, 7);
    const end = endField === undefined ? start : parseNumber(endField, 0, 7);
    if (start === null || end === null || start > end || rest.length > 0) {
      return null;
    }
    for (let day = start; day <= end; day++) {
      weekdays.add(day % 7);
    }
  }
  return weekdays.size > 0 ? [...weekdays].sort((a, b) => a - b) : null;
}

/**
 * Reads a crontab as one of the schedules the picker offers. Anything else is custom.
 */
export function parseCrontab(crontab: string): Schedule {
  const custom: Schedule = {kind: 'custom', crontab};
  const fields = crontab.trim().split(/\s+/);
  const [minuteField, hourField, dayOfMonthField, monthField, weekdayField] = fields;
  const minute = parseNumber(minuteField, 0, 59);
  if (fields.length !== 5 || minute === null || monthField !== '*') {
    return custom;
  }

  const anyDayOfMonth = dayOfMonthField === '*';
  const anyWeekday = weekdayField === '*';
  if (hourField === '*') {
    return anyDayOfMonth && anyWeekday ? {kind: 'hourly', minute} : custom;
  }

  const hour = parseNumber(hourField, 0, 23);
  if (hour === null) {
    return custom;
  }
  if (anyDayOfMonth && anyWeekday) {
    return {kind: 'daily', hour, minute};
  }
  if (anyDayOfMonth) {
    const weekdays = parseWeekdays(weekdayField);
    return weekdays ? {kind: 'weekly', hour, minute, weekdays} : custom;
  }
  const dayOfMonth = parseNumber(dayOfMonthField, 1, 31);
  return anyWeekday && dayOfMonth !== null
    ? {kind: 'monthly', hour, minute, dayOfMonth}
    : custom;
}

export function toCrontab(schedule: Schedule): string {
  switch (schedule.kind) {
    case 'hourly':
      return `${schedule.minute} * * * *`;
    case 'daily':
      return `${schedule.minute} ${schedule.hour} * * *`;
    case 'weekly':
      return `${schedule.minute} ${schedule.hour} * * ${schedule.weekdays.join(',')}`;
    case 'monthly':
      return `${schedule.minute} ${schedule.hour} ${schedule.dayOfMonth} * *`;
    case 'custom':
      return schedule.crontab;
    default:
      return schedule satisfies never;
  }
}

/**
 * Switches a schedule to another kind, keeping its time of day
 */
export function changeScheduleKind(schedule: Schedule, kind: ScheduleKind): Schedule {
  const hour = 'hour' in schedule ? schedule.hour : 9;
  const minute = 'minute' in schedule ? schedule.minute : 0;
  switch (kind) {
    case 'hourly':
      return {kind, minute};
    case 'daily':
      return {kind, hour, minute};
    case 'weekly':
      return {kind, hour, minute, weekdays: [1]};
    case 'monthly':
      return {kind, hour, minute, dayOfMonth: 1};
    case 'custom':
      return {kind, crontab: toCrontab(schedule)};
    default:
      return kind satisfies never;
  }
}
