/**
 * How much of a file's previous duration carries into the next balance file.
 *
 * Each balancer shard times the files that the matching CI shard runs, so a
 * single fast or slow runner skews a whole block of the suite in one direction.
 * The CI split then packs too many or too few files into that shard. Blending
 * with the previous run keeps one noisy run from moving the split by more than
 * half of its error.
 */
const PREVIOUS_WEIGHT = 0.5;

/**
 * Blends the durations from this run with the previous balance file.
 *
 * Only files timed in this run are kept, so deleted tests drop out. Files
 * without a previous duration use the new duration as is.
 */
export function smoothBalance(
  current: Record<string, number>,
  previous: Record<string, number>
): Record<string, number> {
  const smoothed: Record<string, number> = {};
  for (const [test, duration] of Object.entries(current)) {
    const previousDuration = previous[test];
    smoothed[test] =
      previousDuration === undefined
        ? duration
        : Math.round(
            PREVIOUS_WEIGHT * previousDuration + (1 - PREVIOUS_WEIGHT) * duration
          );
  }
  return smoothed;
}
