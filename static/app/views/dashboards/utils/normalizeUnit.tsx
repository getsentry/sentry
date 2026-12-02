import {
  DURATION_UNIT_MULTIPLIERS,
  RATE_UNIT_MULTIPLIERS,
  SIZE_UNIT_MULTIPLIERS,
} from 'sentry/utils/discover/fields';

export function normalizeUnit(value: number, unit: string, dataType: string): number {
  const multipliers: Record<string, number> | undefined =
    dataType === 'rate'
      ? RATE_UNIT_MULTIPLIERS
      : dataType === 'duration'
        ? DURATION_UNIT_MULTIPLIERS
        : dataType === 'size'
          ? SIZE_UNIT_MULTIPLIERS
          : undefined;
  return value * (multipliers ? (multipliers[unit] ?? NaN) : 1);
}
