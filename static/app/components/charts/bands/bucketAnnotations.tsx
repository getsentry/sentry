import sortedLastIndex from 'lodash/sortedLastIndex';

import type {AnnotationItem} from 'sentry/components/charts/annotations/types';

import type {BandBucket} from './bandShapes';

export interface AnnotationBucket extends BandBucket {
  items: AnnotationItem[];
}

/**
 * The bucket holding `time`. `buckets` must be sorted by `start`, and `starts`
 * are their starts, passed in so repeated lookups don't rebuild them.
 */
export function findBucket<T extends BandBucket>(
  buckets: readonly T[],
  starts: readonly number[],
  time: number
): T | undefined {
  const bucket = buckets[sortedLastIndex(starts, time) - 1];
  return bucket && time < bucket.end ? bucket : undefined;
}

/**
 * Puts each annotation in the chart bucket it starts in, so annotation buckets
 * line up with the other bands. `buckets` must be sorted by `start`. Every
 * bucket is returned, including those without annotations, and annotations
 * outside every bucket are left out.
 */
export function bucketAnnotations<T extends Pick<AnnotationItem, 'start'>>(
  items: readonly T[],
  buckets: readonly BandBucket[]
): Array<BandBucket & {items: T[]}> {
  const starts = buckets.map(bucket => bucket.start);
  const itemsByBucket = new Map<BandBucket, T[]>();

  for (const item of items) {
    const bucket = findBucket(buckets, starts, item.start);
    if (!bucket) {
      continue;
    }

    const itemsInBucket = itemsByBucket.get(bucket) ?? [];
    itemsInBucket.push(item);
    itemsByBucket.set(bucket, itemsInBucket);
  }

  return buckets.map(bucket => ({...bucket, items: itemsByBucket.get(bucket) ?? []}));
}
