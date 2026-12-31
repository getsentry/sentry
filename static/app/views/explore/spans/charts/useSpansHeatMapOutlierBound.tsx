import {useQueries} from '@tanstack/react-query';
import {parseAsStringLiteral, useQueryState} from 'nuqs';

import {normalizeDateTimeParams} from 'sentry/components/pageFilters/parse';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import type {PageFilters} from 'sentry/types/core';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {defined} from 'sentry/utils/defined';
import {DiscoverDatasets} from 'sentry/utils/discover/types';
import {useOrganization} from 'sentry/utils/useOrganization';
import {SAMPLING_MODE} from 'sentry/views/explore/hooks/useProgressiveQuery';

import type {SpansHeatMapYAxis} from './spansHeatMap';

const SAMPLE_WINDOW_MS = 60 * 60 * 1000;

// Only clip when it at least doubles the resolution of the remaining rows,
// otherwise hiding spans isn't worth it.
const MIN_CLIP_GAIN = 2;

// Standard normal quantiles for p95 and p99.
const Z_P95 = 1.6449;
const Z_P99 = 2.3263;

export const OUTLIER_CUTOFFS = ['p99.9', 'p99.99'] as const;
export type OutlierCutoff = (typeof OUTLIER_CUTOFFS)[number];

export const OUTLIERS_OFF = 'off';
export type OutlierCutoffOption = OutlierCutoff | typeof OUTLIERS_OFF;

// Below `minSampleCount` spans in the sample window the cutoff is less than one
// span, and the extrapolation isn't backed by enough data to be worth trusting.
const CUTOFF_QUANTILES: Record<OutlierCutoff, {minSampleCount: number; z: number}> = {
  'p99.9': {minSampleCount: 1_000, z: 3.0902},
  'p99.99': {minSampleCount: 10_000, z: 3.719},
};

type OutlierBoundResponse = {data: Array<Record<string, number | null>>};

interface HeatMapYBounds {
  yMax: number;
  yMin: number;
}

export interface SpansHeatMapOutlierBound {
  bounds: Partial<Record<OutlierCutoff, HeatMapYBounds>>;
  isPending: boolean;
}

interface UseSpansHeatMapOutlierBoundsOptions {
  enabled: boolean;
  query: string;
  yAxes: readonly SpansHeatMapYAxis[];
}

const outlierCutoffParser = parseAsStringLiteral([
  ...OUTLIER_CUTOFFS,
  OUTLIERS_OFF,
]).withDefault(OUTLIER_CUTOFFS[0]);

/**
 * The outlier cutoff selected for every heat map on the page.
 */
export function useSpansHeatMapOutlierCutoff() {
  return useQueryState('outlierCutoff', outlierCutoffParser);
}

/**
 * Picks default heat map Y-axis bounds so a handful of extreme spans don't
 * squash the rest of the distribution into the bottom few rows.
 *
 * Fetches p0, p95, p99 and max over the most recent hour of the selected window
 * at the highest accuracy tier, then extrapolates each cutoff from a log-normal fit
 * through p95 and p99. Fitting only the tail matters: an unfiltered query mixes
 * very different span types, so a fit through p50 badly overshoots.
 *
 * A cutoff is skipped when it would fall below one span in the sample, or when
 * the slowest span isn't far enough past it for clipping to buy much resolution.
 *
 * Returns one result per Y axis, in the same order.
 */
export function useSpansHeatMapOutlierBounds({
  enabled,
  query,
  yAxes,
}: UseSpansHeatMapOutlierBoundsOptions): SpansHeatMapOutlierBound[] {
  const organization = useOrganization();
  const {selection, isReady} = usePageFilters();

  const isActive = enabled && isReady;

  const results = useQueries({
    queries: yAxes.map(yAxis => ({
      ...apiOptions.as<OutlierBoundResponse>()(
        '/organizations/$organizationIdOrSlug/events/',
        {
          path: {organizationIdOrSlug: organization.slug},
          query: {
            dataset: DiscoverDatasets.SPANS,
            field: Object.values(getFields(yAxis)),
            query,
            per_page: 1,
            project: selection.projects,
            environment: selection.environments,
            sampling: SAMPLING_MODE.HIGH_ACCURACY,
            referrer: 'api.explore.spans-heatmap-outlier-bound',
            ...normalizeDateTimeParams(sampleWindow(selection.datetime)),
          },
          staleTime: Infinity,
        }
      ),
      enabled: isActive,
    })),
  });

  return yAxes.map((yAxis, i) => {
    if (!isActive) {
      return {isPending: false, bounds: {}};
    }

    const {data, isPending} = results[i]!;
    const row = data?.data[0];
    const fields = getFields(yAxis);
    return {
      isPending,
      bounds: row
        ? estimateBounds({
            p0: row[fields.p0] ?? null,
            p95: row[fields.p95] ?? null,
            p99: row[fields.p99] ?? null,
            max: row[fields.max] ?? null,
            count: row[fields.count] ?? null,
          })
        : {},
    };
  });
}

function getFields(yAxis: SpansHeatMapYAxis) {
  return {
    p0: `min(${yAxis})`,
    p95: `p95(${yAxis})`,
    p99: `p99(${yAxis})`,
    max: `max(${yAxis})`,
    count: 'count()',
  };
}

function sampleWindow(datetime: PageFilters['datetime']): PageFilters['datetime'] {
  if (defined(datetime.start) && defined(datetime.end)) {
    const end = new Date(datetime.end);
    return {
      start: new Date(end.getTime() - SAMPLE_WINDOW_MS),
      end,
      period: null,
      utc: datetime.utc,
    };
  }
  return {start: null, end: null, period: '1h', utc: datetime.utc};
}

/**
 * With a log-normal fit through p95 and p99, σ = ln(p99 / p95) / (z99 − z95),
 * so a cutoff with quantile z lands at p99 · (p99 / p95)^((z − z99) / (z99 − z95)).
 */
function estimateBounds({
  p0,
  p95,
  p99,
  max,
  count,
}: Record<'p0' | 'p95' | 'p99' | 'max' | 'count', number | null>): Partial<
  Record<OutlierCutoff, HeatMapYBounds>
> {
  if (!defined(p0) || !p95 || !p99 || !max || !count || p99 <= p95) {
    return {};
  }

  const bounds: Partial<Record<OutlierCutoff, HeatMapYBounds>> = {};
  for (const cutoff of OUTLIER_CUTOFFS) {
    const {minSampleCount, z} = CUTOFF_QUANTILES[cutoff];
    if (count < minSampleCount) {
      continue;
    }
    const yMax = p99 * Math.pow(p99 / p95, (z - Z_P99) / (Z_P99 - Z_P95));
    if (max - p0 >= MIN_CLIP_GAIN * (yMax - p0)) {
      bounds[cutoff] = {yMin: p0, yMax};
    }
  }
  return bounds;
}
