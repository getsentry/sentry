export type CountUnit = 'count';

export type PercentageUnit = 'percentage';

export type PercentChangeUnit = 'percent_change';

export enum CurrencyUnit {
  USD = 'usd',
}

export enum DurationUnit {
  NANOSECOND = 'nanosecond',
  MICROSECOND = 'microsecond',
  MILLISECOND = 'millisecond',
  SECOND = 'second',
  MINUTE = 'minute',
  HOUR = 'hour',
  DAY = 'day',
  WEEK = 'week',
  MONTH = 'month',
  YEAR = 'year',
}

// Durations normalized to millisecond unit
export const DURATION_UNIT_MULTIPLIERS: Record<DurationUnit, number> = {
  nanosecond: 1 / 1000 ** 2,
  microsecond: 1 / 1000,
  millisecond: 1,
  second: 1000,
  minute: 1000 * 60,
  hour: 1000 * 60 * 60,
  day: 1000 * 60 * 60 * 24,
  week: 1000 * 60 * 60 * 24 * 7,
  month: 1000 * 60 * 60 * 24 * 30,
  year: 1000 * 60 * 60 * 24 * 365,
};

export const DURATION_UNIT_LABELS: Record<DurationUnit, string> = {
  nanosecond: 'ns',
  microsecond: 'μs',
  millisecond: 'ms',
  second: 's',
  minute: 'min',
  hour: 'hr',
  day: 'd',
  week: 'wk',
  month: 'mo',
  year: 'yr',
};

export enum SizeUnit {
  BIT = 'bit',
  BYTE = 'byte',
  KIBIBYTE = 'kibibyte',
  KILOBYTE = 'kilobyte',
  MEBIBYTE = 'mebibyte',
  MEGABYTE = 'megabyte',
  GIBIBYTE = 'gibibyte',
  GIGABYTE = 'gigabyte',
  TEBIBYTE = 'tebibyte',
  TERABYTE = 'terabyte',
  PEBIBYTE = 'pebibyte',
  PETABYTE = 'petabyte',
  EXBIBYTE = 'exbibyte',
  EXABYTE = 'exabyte',
}

// NOTE: These units are treated as base 10 (SI) vs. base 2 (IEC). That
// intuitively makes sense for units like "kilobyte" (vs. kibibyte) where the
// unit itself indicates its base. If this list contains "byte" (the default
// unit for size data in Sentry), "byte" becomes a base 10 unit everywhere. That
// will force effectively all tables and chart to format size data multipliers
// using base 10. This is not a problem, it's just an important implication to
// be aware of.
export const ABYTE_UNITS = [
  'byte',
  'kilobyte',
  'megabyte',
  'gigabyte',
  'terabyte',
  'petabyte',
  'exabyte',
];

// Sizes normalized to byte unit
export const SIZE_UNIT_MULTIPLIERS: Record<SizeUnit, number> = {
  bit: 1 / 8,
  byte: 1,
  kibibyte: 1024,
  mebibyte: 1024 ** 2,
  gibibyte: 1024 ** 3,
  tebibyte: 1024 ** 4,
  pebibyte: 1024 ** 5,
  exbibyte: 1024 ** 6,
  kilobyte: 1000,
  megabyte: 1000 ** 2,
  gigabyte: 1000 ** 3,
  terabyte: 1000 ** 4,
  petabyte: 1000 ** 5,
  exabyte: 1000 ** 6,
};

export enum RateUnit {
  PER_SECOND = '1/second',
  PER_MINUTE = '1/minute',
  PER_HOUR = '1/hour',
}

// Rates normalized to /second unit
export const RATE_UNIT_MULTIPLIERS: Record<RateUnit, number> = {
  [RateUnit.PER_SECOND]: 1,
  [RateUnit.PER_MINUTE]: 1 / 60,
  [RateUnit.PER_HOUR]: 1 / (60 * 60),
};

export const RATE_UNIT_LABELS: Record<RateUnit, string> = {
  [RateUnit.PER_SECOND]: '/s',
  [RateUnit.PER_MINUTE]: '/min',
  [RateUnit.PER_HOUR]: '/hr',
};

export const RATE_UNIT_TITLE: Record<RateUnit, string> = {
  [RateUnit.PER_SECOND]: 'Per Second',
  [RateUnit.PER_MINUTE]: 'Per Minute',
  [RateUnit.PER_HOUR]: 'Per Hour',
};

export enum FractionUnit {
  RATIO = 'ratio', // 1 means 100%
  PERCENT = 'percent', // 100 means 100%
}

// Fractions normalized to a ratio of 1
export const FRACTION_UNIT_MULTIPLIERS: Record<FractionUnit, number> = {
  [FractionUnit.RATIO]: 1,
  [FractionUnit.PERCENT]: 1 / 100,
};

export type DataUnit = DurationUnit | SizeUnit | RateUnit | FractionUnit | null;
