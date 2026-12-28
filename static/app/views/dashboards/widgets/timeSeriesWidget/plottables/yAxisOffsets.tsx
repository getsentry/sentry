/**
 * Where the areas stacked on one Y axis sit, so that a custom series drawn over
 * an area, like its low confidence stripes, can line up with it. ECharts stacks
 * the areas itself, but it doesn't expose where it put them, so this repeats
 * its stacking rules.
 *
 * ECharts stacks one timestamp at a time. Each value goes on top of the nearest
 * area under it whose top is on the same side of zero:
 *
 * - Positive values stack on positive tops and negative values on negative
 *   tops, so the two grow away from zero in opposite directions. This is
 *   ECharts' default `stackStrategy`, `'samesign'`
 * - A zero stacks on the nearest top of either sign. Nothing stacks on a top
 *   of exactly zero
 * - A missing value is skipped, so the areas above stack as if that area
 *   weren't there
 * - A value with nothing to stack on starts at the Y axis value closest to
 *   zero. That's zero, unless the axis doesn't reach zero
 *
 * For example, stacking areas A, B, C, and D with the values 10, -5, null,
 * and 3 at one timestamp: A spans 0 to 10, B spans 0 to -5, C isn't drawn,
 * and D spans 10 to 13.
 *
 * An area split into segments, like a complete part and an incomplete tail,
 * stacks each segment in its own ECharts stack. The segments of different
 * areas cover the same timestamps, though, so one stack per Y axis puts every
 * value in the same place.
 */
export class YAxisOffsets {
  /**
   * The top of each area stacked so far at each timestamp, from the bottom of
   * the stack up. An area with no value at a timestamp has no top there
   */
  readonly #tops: ReadonlyMap<number, readonly number[]>;

  constructor(tops: ReadonlyMap<number, readonly number[]> = new Map()) {
    this.#tops = tops;
  }

  /**
   * Where `value` at `timestamp` sits when it goes on top of the stack.
   * `bottom` is `undefined` when the value has nothing to stack on, because
   * only the chart knows where its Y axis value closest to zero is
   */
  place(timestamp: number, value: number): {top: number; bottom?: number} {
    const bottom = this.#tops.get(timestamp)?.findLast(top => canStackOn(top, value));

    return {top: value + (bottom ?? 0), bottom};
  }

  /**
   * A copy of the stack with an area added on top
   */
  stack(items: ReadonlyArray<{timestamp: number; value: number | null}>): YAxisOffsets {
    const tops = new Map(this.#tops);

    for (const {timestamp, value} of items) {
      if (value === null) {
        continue;
      }

      tops.set(timestamp, [
        ...(tops.get(timestamp) ?? []),
        this.place(timestamp, value).top,
      ]);
    }

    return new YAxisOffsets(tops);
  }
}

function canStackOn(top: number, value: number): boolean {
  if (value > 0) {
    return top > 0;
  }

  if (value < 0) {
    return top < 0;
  }

  return top !== 0;
}
