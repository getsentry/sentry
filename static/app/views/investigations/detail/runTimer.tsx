import {useEffect, useState} from 'react';

import {
  getInvestigationActiveTime,
  isOnlyNextStepPending,
} from 'sentry/views/investigations/runState';
import type {
  InvestigationOrchestration,
  WorkflowReport,
} from 'sentry/views/investigations/types';

interface RunElapsedSeconds {
  seconds: number | null;
  ticking: boolean;
}

interface RunTimingSnapshot extends RunElapsedSeconds {
  key: string;
}

export function useRunElapsedSeconds({
  orchestration,
  report,
}: {
  orchestration?: InvestigationOrchestration | null;
  report?: WorkflowReport | null;
}): RunElapsedSeconds {
  const [settledSeconds, setSettledSeconds] = useState<{
    runKey: string;
    seconds: number;
  } | null>(null);

  let snapshot: RunTimingSnapshot = {key: '', seconds: null, ticking: false};
  if (report) {
    const elapsed = report.queued
      ? report.elapsedSeconds
      : (report.activeSeconds ?? report.elapsedSeconds);
    const ticking =
      report.queued ||
      (typeof report.activeSeconds === 'number'
        ? report.clockRunning === true
        : report.active);
    snapshot = {
      key: `${report.runId}:${elapsed}:${ticking}`,
      seconds: typeof elapsed === 'number' ? elapsed : null,
      ticking,
    };
  } else if (orchestration) {
    const runKey = `${orchestration.runId}:${orchestration.generation}`;
    const settled = isOnlyNextStepPending(orchestration);
    const activeTime = getInvestigationActiveTime(orchestration);
    const active = activeTime?.active ?? false;
    let seconds = activeTime?.seconds ?? null;

    const frozenSeconds =
      settledSeconds?.runKey === runKey ? settledSeconds.seconds : null;
    if (settled && seconds !== null) {
      if (frozenSeconds === null) {
        setSettledSeconds({runKey, seconds});
      } else {
        seconds = frozenSeconds;
      }
    } else if (
      frozenSeconds !== null &&
      seconds !== null &&
      orchestration.status === 'completed'
    ) {
      seconds = frozenSeconds;
    } else if (settledSeconds !== null) {
      setSettledSeconds(null);
    }

    snapshot = {
      key: `${runKey}:${orchestration.serverTime}:${seconds}:${active}`,
      seconds,
      ticking: active,
    };
  }

  const ticking = snapshot.seconds !== null && snapshot.ticking;
  const localSeconds = useLocalSeconds(snapshot.key, ticking ? snapshot.seconds : null);
  return {
    seconds: snapshot.seconds === null ? null : snapshot.seconds + localSeconds,
    ticking,
  };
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
          setLocal(prev =>
            prev.key === snapshotKey
              ? {key: snapshotKey, seconds: (performance.now() - receivedAt) / 1000}
              : prev
          );
          scheduleTick();
        },
        stepMs - (Math.floor(totalMs) % stepMs)
      );
    };
    scheduleTick();
    return () => window.clearTimeout(timer);
  }, [snapshotKey, tickingFromSeconds]);

  return local.key === snapshotKey ? local.seconds : 0;
}
