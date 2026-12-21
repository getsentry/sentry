import {mergeTimeRanges, type TimeRange} from './mergeTimeRanges';

type BucketTimeRangesOptions = {
  /**
   * Where a bucket's timestamp sits in the time the bucket covers:
   * - `start`: the bucket runs for `interval` from its timestamp, the slot a
   *   heat map column fills
   * - `center`: the bucket spans half an `interval` either side of its
   *   timestamp, the slot a bar fills, with a line's point in the middle
   */
  alignment: 'start' | 'center';
  /**
   * Bucket width, in milliseconds
   */
  interval: number;
  /**
   * Where the buckets stop. A centered bucket at the edge of the data reaches
   * half an interval past it, which grows the X axis, so pass the data's first
   * and last timestamps
   */
  bounds?: TimeRange;
};

/**
 * The time covered by the buckets at `timestamps`, as sorted time ranges that
 * don't overlap or touch
 */
export function bucketTimeRanges(
  timestamps: readonly number[],
  {alignment, interval, bounds}: BucketTimeRangesOptions
): TimeRange[] {
  const offset = alignment === 'center' ? interval / 2 : 0;
  const timeRanges = timestamps.map(timestamp => ({
    start: timestamp - offset,
    end: timestamp - offset + interval,
  }));

  return mergeTimeRanges(
    bounds
      ? timeRanges
          .map(({start, end}) => ({
            start: Math.max(start, bounds.start),
            end: Math.min(end, bounds.end),
          }))
          .filter(({start, end}) => start < end)
      : timeRanges
  );
}
