import type {Frame as StacktraceFrame} from 'sentry/types/event';

/**
 * Checks if the stacktrace frames contain flamegraph data.
 * Flamegraph data is present when frames have parentIndex values set.
 */
export function hasFlamegraphData(frames: StacktraceFrame[] | undefined): boolean {
  if (!frames || frames.length === 0) {
    return false;
  }

  // Flamegraph data is present when parentIndex is set (not null/undefined).
  return frames.some(
    frame => frame.parentIndex !== null && frame.parentIndex !== undefined
  );
}
