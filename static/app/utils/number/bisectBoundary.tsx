/**
 * Finds where `predicate` switches from true to false between `low` and
 * `high`, by bisection. `side` says at which end `predicate` is true. The
 * result is on that side of the switch, so `predicate` is true for it, unless
 * `predicate` is false over the whole range
 */
export function bisectBoundary(
  low: number,
  high: number,
  predicate: (value: number) => boolean,
  side: 'low' | 'high'
): number {
  for (let step = 0; step < 30; step++) {
    const middle = (low + high) / 2;
    if (predicate(middle) === (side === 'low')) {
      low = middle;
    } else {
      high = middle;
    }
  }

  return side === 'low' ? low : high;
}
