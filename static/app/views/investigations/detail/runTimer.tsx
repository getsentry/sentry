import {useEffect, useState} from 'react';

import {
  getInvestigationActiveTime,
  isOnlyNextStepPending,
} from 'sentry/views/investigations/runState';
import {getSeerStatusBlock} from 'sentry/views/investigations/statusBlock/getSeerStatusBlock';
import type {SeerStatusBlockVariant} from 'sentry/views/investigations/statusBlock/seerStatusBlock';
import type {
  InvestigationDetail,
  InvestigationOrchestration,
  WorkflowReport,
} from 'sentry/views/investigations/types';

interface RunStatus {
  statusLabel: string;
  variant: SeerStatusBlockVariant;
}

export interface InvestigationRun {
  isLoading: boolean;
  seconds: number | null;
  status: RunStatus | null;
}

interface RunTimingSnapshot {
  key: string;
  seconds: number | null;
  ticking: boolean;
}

const NO_TIMING: RunTimingSnapshot = {key: '', seconds: null, ticking: false};

/**
 * The run behind an investigation: its Seer workflow report when it has one,
 * otherwise its agentic orchestration. Manual and template investigations have
 * neither, and get `null`.
 */
export function useInvestigationRun({
  investigation,
  orchestration,
  orchestrationPending,
  workflowStatus,
}: {
  investigation: InvestigationDetail;
  orchestration: InvestigationOrchestration | undefined;
  /** The orchestration query's `isPending`, which ends when it errors too. */
  orchestrationPending: boolean;
  workflowStatus: RunStatus | null | undefined;
}): InvestigationRun | null {
  const workflow = investigation.workflowReport;
  const orchestrationTiming = useOrchestrationTiming(
    workflow ? undefined : orchestration
  );
  const timing = workflow ? getWorkflowTiming(workflow) : orchestrationTiming;
  const ticking = timing.seconds !== null && timing.ticking;
  const localSeconds = useLocalSeconds(timing.key, ticking ? timing.seconds : null);

  if (!workflow && !investigation.orchestration) {
    return null;
  }
  return {
    status:
      workflowStatus ??
      (investigation.orchestration && orchestration
        ? getSeerStatusBlock(orchestration)
        : null),
    seconds: timing.seconds === null ? null : timing.seconds + localSeconds,
    isLoading: !workflow && orchestrationPending,
  };
}

function getWorkflowTiming(report: WorkflowReport): RunTimingSnapshot {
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

function useOrchestrationTiming(
  orchestration: InvestigationOrchestration | undefined
): RunTimingSnapshot {
  const [settledSeconds, setSettledSeconds] = useState<{
    runKey: string;
    seconds: number;
  } | null>(null);
  if (!orchestration) {
    return NO_TIMING;
  }

  const runKey = `${orchestration.runId}:${orchestration.generation}`;
  const settled = isOnlyNextStepPending(orchestration);
  const activeTime = getInvestigationActiveTime(orchestration);
  const active = activeTime?.active ?? false;
  let seconds = activeTime?.seconds ?? null;

  const frozenSeconds = settledSeconds?.runKey === runKey ? settledSeconds.seconds : null;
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

  return {
    key: `${runKey}:${orchestration.serverTime}:${seconds}:${active}`,
    seconds,
    ticking: active,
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
