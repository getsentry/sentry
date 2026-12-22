export interface TimeRange {
  end: number;
  start: number;
}

/**
 * A time range, with the items whose timestamps fall in it, such as the data
 * points of a time series. `data` is always an array, so that two time ranges
 * can merge by joining their arrays. Holding anything else would need a way to
 * say how to merge it
 */
export interface TimeRangeWithData<T> extends TimeRange {
  data: readonly T[];
}

interface BucketOptions {
  /**
   * Where an item's bucket sits. `start` runs from the item's timestamp to one
   * interval after it. `center` runs from half an interval before the timestamp
   * to half an interval after, the slot that a bar fills
   */
  alignment: 'start' | 'center';
  /**
   * Width of a bucket, in milliseconds
   */
  interval: number;
  /**
   * Cuts buckets off at these timestamps. Pass the first and last timestamps of
   * the whole series, because a time range past them grows the chart's X axis.
   * If both are the same, the series has only one bucket, which keeps its width
   */
  bounds?: {end: number | null; start: number | null};
}

/**
 * The time that some data covers, such as a series' low confidence buckets. It
 * holds sorted time ranges that don't overlap or touch, each with its own data.
 * The data is optional, for when only the time matters
 */
export class DataTimeline<T> {
  readonly timeRanges: ReadonlyArray<TimeRangeWithData<T>>;

  /**
   * @param timeRanges Time ranges in any order. Those that overlap or touch
   * merge into one, along with their data. A time range without `data` gets an
   * empty array
   */
  constructor(timeRanges: ReadonlyArray<TimeRange & {data?: readonly T[]}>) {
    const merged: Array<TimeRange & {data: T[]}> = [];

    const sorted = timeRanges.toSorted((a, b) => a.start - b.start);
    for (const {start, end, data = []} of sorted) {
      const previous = merged.at(-1);
      if (previous && start <= previous.end) {
        previous.end = Math.max(previous.end, end);
        for (const datum of data) {
          previous.data.push(datum);
        }
      } else {
        merged.push({start, end, data: [...data]});
      }
    }

    this.timeRanges = merged;
  }

  /**
   * The time covered by the buckets of some time series items
   */
  static fromTimeSeriesItems<T extends {timestamp: number}>(
    items: readonly T[],
    {interval, alignment, bounds}: BucketOptions
  ): DataTimeline<T> {
    const offset = alignment === 'center' ? interval / 2 : 0;
    const min = bounds?.start ?? -Infinity;
    const max = bounds?.end ?? Infinity;
    const hasWidth = min < max;

    return new DataTimeline(
      items.map(item => {
        const start = item.timestamp - offset;
        const end = start + interval;

        return {
          start: hasWidth ? Math.max(start, min) : start,
          end: hasWidth ? Math.min(end, max) : end,
          data: [item],
        };
      })
    );
  }

  /**
   * The time covered by any of `timelines`, with the data of all of them
   */
  static union<T>(timelines: ReadonlyArray<DataTimeline<T>>): DataTimeline<T> {
    return new DataTimeline(timelines.flatMap(({timeRanges}) => timeRanges));
  }

  get isEmpty(): boolean {
    return this.timeRanges.length === 0;
  }

  get start(): number | null {
    return this.timeRanges.at(0)?.start ?? null;
  }

  get end(): number | null {
    return this.timeRanges.at(-1)?.end ?? null;
  }

  /**
   * Total time covered, in milliseconds. Time between the ranges doesn't count
   */
  get duration(): number {
    return this.timeRanges.reduce((total, {start, end}) => total + (end - start), 0);
  }

  /**
   * How much time this timeline covers, as a share of the time `whole` covers.
   * 0 if `whole` covers no time
   */
  shareOf(whole: DataTimeline<unknown>): number {
    return whole.duration === 0 ? 0 : this.duration / whole.duration;
  }

  /**
   * The time range that `timestamp` falls in. A time range includes its start,
   * but not its end
   */
  at(timestamp: number): TimeRangeWithData<T> | undefined {
    return this.timeRanges.find(({start, end}) => start <= timestamp && timestamp < end);
  }
}
