import type {PageFilters} from 'sentry/types/core';
import {getAggregateAlias} from 'sentry/utils/discover/fields';
import {getIntervalOptionsForPageFilter} from 'sentry/utils/useChartInterval';
import {Mode} from 'sentry/views/explore/contexts/pageParamsContext/mode';
import {VisualizeFunction} from 'sentry/views/explore/queryParams/visualize';
import type {BaseVisualize} from 'sentry/views/explore/queryParams/visualize';

interface PageFilterParams {
  end?: string;
  environments?: string[];
  projects?: Array<string | number>;
  start?: string;
  statsPeriod?: string;
}

/**
 * Project IDs may arrive as strings or numbers. URL builders take the numeric
 * `PageFilters` shape. An empty project list is meaningful rather than absent:
 * the builders encode it as the "My Projects" selection.
 */
export function toPageFilters({
  projects,
  environments,
  statsPeriod,
  start,
  end,
}: PageFilterParams): PageFilters {
  return {
    projects: projects?.map(Number).filter(Number.isInteger) ?? [],
    environments: environments ?? [],
    datetime: {
      period: statsPeriod ?? null,
      start: start ?? null,
      end: end ?? null,
      utc: null,
    },
  };
}

/**
 * The interval Explore's charts start on for the embed's range, so a preview
 * buckets the same way as the page its link opens. An embed's own `interval`
 * wins.
 */
export function getQueryEmbedInterval(
  data: PageFilterParams & {interval?: string}
): string {
  return (
    data.interval ??
    getIntervalOptionsForPageFilter(toPageFilters(data).datetime)[0]!.value
  );
}

// Seer sends one `sort`, but an aggregate has two spellings: `p95(span.duration)`
// and its alias `p95_span_duration`. Each consumer takes only one, and neither
// reports a mismatch. `EventView` keeps only the alias and silently drops any
// other sort, while the events API rejects a sort that names no selected field
// with "Cannot sort by a field that is not selected". So normalize at each edge
// instead of trusting the spelling that arrived, and fall back to the default
// ordering rather than forwarding a sort the fields don't name.

/** Finds which of `fields` a sort names, in either spelling. */
export function findSortedField(sort: string, fields: string[]): string | undefined {
  const field = sort.startsWith('-') ? sort.slice(1) : sort;
  return fields.find(item => item === field || getAggregateAlias(item) === field);
}

/** Alias spelling, for the events API. Unrecognised sorts fall back. */
export function toEventsApiSort(
  sort: string | undefined,
  fields: string[],
  fallback: string
): string {
  if (!sort) {
    return fallback;
  }

  const field = findSortedField(sort, fields);
  return field
    ? `${sort.startsWith('-') ? '-' : ''}${getAggregateAlias(field)}`
    : fallback;
}

export function toMode(mode: 'samples' | 'aggregate'): Mode {
  return mode === 'aggregate' ? Mode.AGGREGATE : Mode.SAMPLES;
}

export function hasQueryTransformations(
  transformations?: ReadonlyArray<readonly string[]>
): boolean {
  return (
    transformations?.some(axisTransformations => axisTransformations.length > 0) ?? false
  );
}

/**
 * Explore flattens group-bys and chart aggregates into a single ordered
 * `aggregateField` list. The object literals structurally match the `GroupBy`
 * and `BaseVisualize` types each Explore surface declares for itself.
 */
export function toAggregateFields({
  groupBy,
  yAxes,
  transformations,
}: {
  groupBy?: string[];
  transformations?: ReadonlyArray<readonly string[]>;
  yAxes?: string[];
}): Array<{groupBy: string} | BaseVisualize> | undefined {
  const visualizes = hasQueryTransformations(transformations)
    ? (yAxes ?? []).map((yAxis, index) =>
        new VisualizeFunction(yAxis, {
          transformations: transformations?.[index],
        }).serialize()
      )
    : yAxes?.length
      ? [{yAxes}]
      : [];
  const fields = [...(groupBy ?? []).map(field => ({groupBy: field})), ...visualizes];
  return fields.length > 0 ? fields : undefined;
}
