import {useEffect, useState} from 'react';

import type {WorkflowReport} from 'sentry/views/investigations/types';

/**
 * The latest authoritative timing of a run. `useRunSeconds` counts on from it
 * while `ticking`, so only the component that shows the time re-renders.
 */
interface RunTiming {
  key: string;
  seconds: number | null;
  ticking: boolean;
}

const NO_TIMING: RunTiming = {key: '', seconds: null, ticking: false};

export function getWorkflowTiming(report: WorkflowReport): RunTiming {
  const elapsed = report.queued
    ? report.elapsedSeconds
    : (report.activeSeconds ?? report.elapsedSeconds);
  const ticking =
    report.queued ||
    (typeof report.activeSeconds === 'number'
      ? report.clockRunning === true
      : report.active);
  return {
    key: `${report.runId}:${elapsed}:${ticking}`,
    seconds: typeof elapsed === 'number' ? elapsed : null,
    ticking,
  };
}

/** The run's elapsed seconds, counting on from its timing while it ticks. */
export function useRunSeconds(timing: RunTiming | undefined): number | null {
  const {key, seconds, ticking} = timing ?? NO_TIMING;
  const localSeconds = useLocalSeconds(key, ticking ? seconds : null);
  return seconds === null ? null : seconds + localSeconds;
}

function useLocalSeconds(snapshotKey: string, tickingFromSeconds: number | null) {
  const [local, setLocal] = useState({key: snapshotKey, seconds: 0});
  if (local.key !== snapshotKey) {
    setLocal({key: snapshotKey, seconds: 0});
  }

  useEffect(() => {
    if (tickingFromSeconds === null) {
      return;
    }
    // Measure only time since this authoritative snapshot; never use the client's wall clock.
    const receivedAt = performance.now();
    let timer: number;
    const scheduleTick = () => {
      const totalMs = tickingFromSeconds * 1000 + performance.now() - receivedAt;
      // formatElapsedDuration shows tenths under a minute and whole seconds after,
      // so wake only when the shown text can change.
      const stepMs = totalMs < 60_000 ? 100 : 1000;
      timer = window.setTimeout(
        () => {
          setLocal({key: snapshotKey, seconds: (performance.now() - receivedAt) / 1000});
          scheduleTick();
        },
        stepMs - (Math.floor(totalMs) % stepMs)
      );
    };
    scheduleTick();
    return () => window.clearTimeout(timer);
  }, [snapshotKey, tickingFromSeconds]);

  return local.seconds;
}
