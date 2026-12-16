import {
  DurationUnit,
  FractionUnit,
  RateUnit,
  SizeUnit,
  type AggregationOutputType,
  type DataUnit,
} from 'sentry/utils/discover/fields';

export const Y_AXIS_INTEGER_TOLERANCE = 0.000001;

/**
 * A chart with more intervals than this is dense
 */
export const DENSE_INTERVAL_COUNT = 200;

export const FALLBACK_TYPE = 'number';
export const FALLBACK_UNIT_FOR_FIELD_TYPE = {
  number: null,
  integer: null,
  date: null,
  duration: DurationUnit.MILLISECOND,
  percentage: FractionUnit.RATIO,
  string: null,
  size: SizeUnit.BYTE,
  rate: RateUnit.PER_SECOND,
  score: null,
} satisfies Record<AggregationOutputType, DataUnit>;

export const INCOMPLETE_BAR_OPACITY = 0.5;
export const LOW_CONFIDENCE_OPACITY = 0.3;

/**
 * Share of its color a low confidence mark keeps over the background, where
 * it's too thin or dense to hatch
 */
export const LOW_CONFIDENCE_TINT = 0.6;
