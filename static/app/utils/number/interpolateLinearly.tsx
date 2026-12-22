type Point = readonly [x: number, y: number];

/**
 * The `y` at `x` on the straight line through `before` and `after`
 */
export function interpolateLinearly(
  [beforeX, beforeY]: Point,
  [afterX, afterY]: Point,
  x: number
): number {
  if (afterX === beforeX) {
    return beforeY;
  }

  return beforeY + ((afterY - beforeY) * (x - beforeX)) / (afterX - beforeX);
}
