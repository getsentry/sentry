export interface TimeRange {
  end: number;
  start: number;
}

/**
 * A time range, with the data that falls in it
 */
export interface TimeRangeWithData<T> extends TimeRange {
  data: readonly T[];
}

/**
 * The time that some data covers, such as a series' low confidence buckets. It
 * holds sorted time ranges that don't overlap or touch, each with its own data
 */
export class DataTimeline<T> {
  readonly timeRanges: ReadonlyArray<TimeRangeWithData<T>>;

  /**
   * @param timeRanges Time ranges in any order. Those that overlap or touch
   * merge into one, along with their data
   */
  constructor(timeRanges: ReadonlyArray<TimeRangeWithData<T>>) {
    const merged: Array<TimeRange & {data: T[]}> = [];

    for (const {start, end, data} of timeRanges.toSorted((a, b) => a.start - b.start)) {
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
   * The time covered by a time series' buckets, or only by those that pass
   * `isIncluded`. A bucket spans half an interval either side of its timestamp,
   * the slot a bar fills.
   *
   * Buckets stop at the time series' first and last timestamps, because a time
   * range past the data grows the chart's X axis. A lone bucket has no span to
   * stop at, so it keeps its width
   */
  static fromTimeSeries<T extends {timestamp: number}>(
    timeSeries: {meta: {interval: number}; values: readonly T[]},
    isIncluded: (item: T) => boolean = () => true
  ): DataTimeline<T> {
    const {
      meta: {interval},
      values,
    } = timeSeries;

    let first = Infinity;
    let last = -Infinity;
    for (const {timestamp} of values) {
      first = Math.min(first, timestamp);
      last = Math.max(last, timestamp);
    }
    const isLoneBucket = first === last;

    return new DataTimeline(
      values.filter(isIncluded).map(item => {
        const start = item.timestamp - interval / 2;
        const end = item.timestamp + interval / 2;

        return {
          start: isLoneBucket ? start : Math.max(start, first),
          end: isLoneBucket ? end : Math.min(end, last),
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
