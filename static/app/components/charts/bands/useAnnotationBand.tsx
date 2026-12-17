import {useMemo} from 'react';
import type {Theme} from '@emotion/react';
import type {CustomSeriesRenderItem} from 'echarts';
import sortedLastIndex from 'lodash/sortedLastIndex';

import {Stack} from '@sentry/scraps/layout';
import {useResolvedTheme} from '@sentry/scraps/theme';

import {
  ANNOTATION_CATEGORIES,
  annotationCategoriesIn,
  totalAnnotationCount,
} from 'sentry/components/charts/annotations/kinds';
import type {
  AnnotationClickHandler,
  AnnotationCount,
} from 'sentry/components/charts/annotations/types';

import {groupBars} from './annotationBucketSize';
import {
  BAND_HEIGHT,
  bandHoverTarget,
  bandLayout,
  bandPill,
  bandTrack,
  bucketHighlight,
  bucketSlot,
  clampRange,
  type BandBucket,
  type BandElement,
} from './bandShapes';
import {bucketAnnotations} from './bucketAnnotations';
import {ChartBandTooltipHeading} from './chartBandTooltip';
import type {ChartBand} from './mergeChartBands';

export const ANNOTATION_BAND_SERIES_ID = '__annotation_band__';

interface CountBucket extends BandBucket {
  items: AnnotationCount[];
}

interface AnnotationBandItem extends CountBucket {
  count: number;
  opacity: number;
  value: [start: number, y: number];
}

function markerOpacity(count: number, averageCount: number): number {
  return Math.min(count / averageCount / 2, 1);
}

function annotationBandRenderItem(
  data: AnnotationBandItem[],
  barInterval: number,
  bandOffset: number,
  theme: Theme
): CustomSeriesRenderItem {
  return function renderAnnotationBandItem(params, api) {
    const bucket = data[params.dataIndex];
    if (!bucket) {
      return null;
    }

    const slot = bucketSlot(bucket, api, barInterval);
    const layout = bandLayout(bucket, bandOffset, params, api);
    if (!slot || !layout) {
      return null;
    }

    const {track, y} = layout;
    const range = clampRange(slot, track);
    const children: BandElement[] = [...bucketHighlight(slot, params, theme)];
    if (bucket.count > 0) {
      children.push(
        bandPill(range, y, theme.tokens.graphics.neutral.vibrant, {
          opacity: bucket.opacity,
        })
      );
    }
    children.push(bandHoverTarget(range, y));

    return {type: 'group', children};
  };
}

function loadingAnnotationBand(buckets: BandBucket[], theme: Theme): ChartBand | null {
  const firstBucket = buckets[0];
  if (!firstBucket) {
    return null;
  }

  const data = [{value: [firstBucket.start, 0]}];
  return {
    id: ANNOTATION_BAND_SERIES_ID,
    buckets: [],
    height: BAND_HEIGHT,
    series: bandOffset => ({
      type: 'custom',
      renderItem: (params, api) => {
        const layout = bandLayout(firstBucket, bandOffset, params, api);
        return layout ? bandTrack(layout.track, layout.y, theme) : null;
      },
      name: ANNOTATION_BAND_SERIES_ID,
      data,
      silent: true,
      animation: false,
      legendHoverLink: false,
    }),
  };
}

/**
 * The counts of the bucket holding `hovered` that start within it.
 */
function countsInRange(
  countBuckets: CountBucket[],
  starts: number[],
  hovered: BandBucket
): AnnotationCount[] | null {
  const bucket = countBuckets[sortedLastIndex(starts, hovered.start) - 1];
  if (!bucket || hovered.start >= bucket.end) {
    return null;
  }

  return bucket.items.filter(
    item => item.start >= hovered.start && item.start < hovered.end
  );
}

interface UseAnnotationBandParams {
  buckets: BandBucket[];
  barsPerBucket?: number;
  counts?: readonly AnnotationCount[];
  isLoading?: boolean;
  onClick?: AnnotationClickHandler;
}

/**
 * A band with a pill for every group of `barsPerBucket` bars that has
 * annotations, shaded by how many it has. Groups without annotations can
 * still be hovered. While `isLoading` and there are no counts yet, the band is
 * an empty track.
 */
export function useAnnotationBand({
  buckets,
  barsPerBucket = 1,
  counts,
  isLoading = false,
  onClick,
}: UseAnnotationBandParams): ChartBand | null {
  const theme = useResolvedTheme();

  return useMemo(() => {
    const countBuckets = bucketAnnotations(
      counts ?? [],
      groupBars(buckets, barsPerBucket)
    );
    const bucketCounts = countBuckets.map(bucket => totalAnnotationCount(bucket.items));
    const nonEmptyCounts = bucketCounts.filter(count => count > 0);
    if (nonEmptyCounts.length === 0) {
      return isLoading ? loadingAnnotationBand(buckets, theme) : null;
    }

    const averageCount =
      nonEmptyCounts.reduce((total, count) => total + count, 0) / nonEmptyCounts.length;
    const data: AnnotationBandItem[] = countBuckets.map((bucket, index) => {
      const count = bucketCounts[index] ?? 0;
      return {
        ...bucket,
        count,
        opacity: markerOpacity(count, averageCount),
        value: [bucket.start, 0],
      };
    });

    const categoriesInBand = annotationCategoriesIn(
      countBuckets.flatMap(bucket => bucket.items)
    );
    const starts = countBuckets.map(bucket => bucket.start);
    const bucketsByStart = new Map(countBuckets.map(bucket => [bucket.start, bucket]));
    const firstBar = buckets[0];
    const barInterval = firstBar ? firstBar.end - firstBar.start : 0;

    return {
      id: ANNOTATION_BAND_SERIES_ID,
      buckets: countBuckets,
      height: BAND_HEIGHT,
      onClick: start => {
        const bucket = bucketsByStart.get(start);
        if (bucket) {
          onClick?.(
            {start: bucket.start, end: bucket.end},
            {
              element: 'band',
              categories: annotationCategoriesIn(bucket.items),
              count: totalAnnotationCount(bucket.items),
            }
          );
        }
      },
      tooltipSection: hovered => {
        const countsInHovered = countsInRange(countBuckets, starts, hovered);
        return countsInHovered ? (
          <Stack as="section" gap="md" padding="lg 0">
            {categoriesInBand.map(category => (
              <ChartBandTooltipHeading
                key={category}
                label={ANNOTATION_CATEGORIES[category].label}
                value={totalAnnotationCount(
                  countsInHovered.filter(item => item.category === category)
                )}
                padding="0 xl"
              />
            ))}
          </Stack>
        ) : null;
      },
      series: bandOffset => ({
        type: 'custom',
        renderItem: annotationBandRenderItem(data, barInterval, bandOffset, theme),
        name: ANNOTATION_BAND_SERIES_ID,
        data,
        color: theme.tokens.graphics.neutral.vibrant,
        animation: false,
        legendHoverLink: false,
      }),
    };
  }, [barsPerBucket, buckets, counts, isLoading, onClick, theme]);
}
