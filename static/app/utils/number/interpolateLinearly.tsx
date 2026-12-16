type Point = readonly [x: number, y: number];

/**
 * The `y` at `x` on the straight-line segments that join `points`, which must
 * be sorted by `x`. Before the first point or after the last, it's the `y` of
 * that point. With no points, it's 0
 */
export function interpolateLinearly(points: readonly Point[], x: number): number {
  const afterIndex = points.findIndex(([pointX]) => pointX >= x);
  const after = points[afterIndex];
  const before = points[afterIndex - 1];

  if (!after) {
    return points.at(-1)?.[1] ?? 0;
  }

  if (!before || after[0] === x) {
    return after[1];
  }

  const [beforeX, beforeY] = before;
  const [afterX, afterY] = after;

  return beforeY + ((afterY - beforeY) * (x - beforeX)) / (afterX - beforeX);
}
