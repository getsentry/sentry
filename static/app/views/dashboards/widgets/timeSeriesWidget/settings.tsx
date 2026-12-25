import {
  DurationUnit,
  FractionUnit,
  RateUnit,
  SizeUnit,
  type AggregationOutputType,
  type DataUnit,
} from 'sentry/utils/discover/fields';

export const Y_AXIS_INTEGER_TOLERANCE = 0.000001;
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
 * ECharts draws line series, areas included, at this `z`. Low confidence marks
 * share it, so their `z2` can place them among the line series' own shapes
 */
export const LINE_SERIES_Z = 3;
