import {mergeTimeRanges, type TimeRange} from './mergeTimeRanges';

type FromBucketsOptions = {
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
 * Sorted time ranges that don't overlap or touch
 */
export class TimeRanges {
  readonly ranges: readonly TimeRange[];

  /**
   * @param ranges Time ranges in any order. Ranges that overlap or touch merge
   * into one
   */
  constructor(ranges: readonly TimeRange[]) {
    this.ranges = mergeTimeRanges(ranges);
  }

  /**
   * The time covered by the buckets at `timestamps`
   */
  static fromBuckets(
    timestamps: readonly number[],
    {alignment, interval, bounds}: FromBucketsOptions
  ): TimeRanges {
    const offset = alignment === 'center' ? interval / 2 : 0;
    const ranges = timestamps.map(timestamp => ({
      start: timestamp - offset,
      end: timestamp - offset + interval,
    }));

    return new TimeRanges(
      bounds
        ? ranges
            .map(({start, end}) => ({
              start: Math.max(start, bounds.start),
              end: Math.min(end, bounds.end),
            }))
            .filter(({start, end}) => start < end)
        : ranges
    );
  }

  /**
   * The time covered by any of `timeRanges`
   */
  static union(timeRanges: readonly TimeRanges[]): TimeRanges {
    return new TimeRanges(timeRanges.flatMap(({ranges}) => ranges));
  }

  get isEmpty(): boolean {
    return this.ranges.length === 0;
  }

  /**
   * Total time covered, in milliseconds
   */
  get duration(): number {
    return this.ranges.reduce((total, {start, end}) => total + (end - start), 0);
  }

  /**
   * The range that `timestamp` falls in. A range includes its start, but not
   * its end
   */
  find(timestamp: number): TimeRange | undefined {
    return this.ranges.find(({start, end}) => start <= timestamp && timestamp < end);
  }
}
