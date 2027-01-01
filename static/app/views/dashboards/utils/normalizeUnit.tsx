import {
  DURATION_UNIT_MULTIPLIERS,
  SIZE_UNIT_MULTIPLIERS,
  type DurationUnit,
  type SizeUnit,
} from 'sentry/utils/discover/fields';
import {RATE_UNIT_MULTIPLIERS, type RateUnit} from 'sentry/utils/discover/rateUnit';

export function normalizeUnit(value: number, unit: string, dataType: string): number {
  const multiplier =
    dataType === 'rate'
      ? RATE_UNIT_MULTIPLIERS[unit as RateUnit]
      : dataType === 'duration'
        ? DURATION_UNIT_MULTIPLIERS[unit as DurationUnit]
        : dataType === 'size'
          ? SIZE_UNIT_MULTIPLIERS[unit as SizeUnit]
          : 1;
  return value * multiplier;
}
