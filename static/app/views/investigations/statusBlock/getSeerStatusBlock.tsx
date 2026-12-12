import {t, tn} from 'sentry/locale';
import {
  getInvestigationActiveTime,
  isOnlyNextStepPending,
} from 'sentry/views/investigations/runState';
import type {
  InvestigationOrchestration,
  InvestigationToolActivity,
  WorkflowReport,
} from 'sentry/views/investigations/types';

import type {SeerStatusBlockVariant} from './seerStatusBlock';
import {isThought, withThoughts, type SeerStatusActivity} from './statusActivity';

type SeerStatusBlockContent = {
  statusLabel: string;
  title: string;
  variant: SeerStatusBlockVariant;
  description?: string;
  meta?: string;
  startTime?: Date;
  toolActivity?: SeerStatusActivity[];
};

/**
 * The tool calls behind the phase the run is in, latest last.
 *
 * Each phase keeps its own list on the projection — the broad scan, each
 * hypothesis under investigation, the report block being written — so the
 * phase picks which one is current. Only hypotheses still being investigated
 * contribute: a settled one's calls are history, not activity.
 */
function getToolActivity(
  projection: InvestigationOrchestration
): SeerStatusActivity[] | undefined {
  let lists: SeerStatusActivity[][] = [];
  switch (projection.phase) {
    case 'intake':
    case 'broad_scan':
      lists = [
        withThoughts(projection.broadScan.toolActivity, projection.broadScan.thoughts),
      ];
      break;
    case 'investigating':
    case 'judging':
      lists = projection.hypotheses
        .filter(hypothesis => hypothesis.effectiveStatus === 'investigating')
        .map(hypothesis => withThoughts(hypothesis.toolActivity, hypothesis.thoughts));
      break;
    case 'reporting':
    case 'metadata':
      lists = [
        withThoughts(
          projection.report.currentBlockToolActivity,
          projection.report.currentBlockThoughts
        ),
      ];
      break;
    default:
      break;
  }
  const activity = inFlightLast(lists);
  return activity.length ? activity : undefined;
}

/**
 * Where a call sorts relative to the others: settled, then queued, then running.
 * Statuses this code does not know yet are treated as settled.
 */
const IN_FLIGHT_RANK: Partial<Record<InvestigationToolActivity['status'], number>> = {
  queued: 1,
  running: 2,
};

/**
 * Reasoning no call has followed yet is what an agent is doing now, so it sorts
 * after every call. Sorted with the running calls instead, one hypothesis's
 * reasoning could land just before another's running call and read as what led
 * to it.
 */
const CURRENT_REASONING_RANK = (IN_FLIGHT_RANK.running ?? 0) + 1;

/**
 * Each entry of one list paired with where it sorts. Reasoning sorts with the
 * call it led to, so sorting never parts the two.
 */
function rankEntries(activity: SeerStatusActivity[]) {
  let nextCallRank = CURRENT_REASONING_RANK;
  return activity
    .toReversed()
    .map(entry => {
      const rank = isThought(entry) ? nextCallRank : (IN_FLIGHT_RANK[entry.status] ?? 0);
      nextCallRank = rank;
      return {entry, rank};
    })
    .reverse();
}

/**
 * Joins the lists, moving calls still in flight to the end and keeping the
 * order within each group.
 *
 * Each list on the projection is latest-last on its own, but hypotheses are
 * investigated in parallel and their calls carry no timestamp, so joining
 * their lists end to end does not give a timeline: one hypothesis's finished
 * call can land after another's running one. The block shows the last call as
 * what the agent is doing now, and a running call is the best evidence of that,
 * so it wins.
 */
function inFlightLast(lists: SeerStatusActivity[][]): SeerStatusActivity[] {
  return lists
    .flatMap(list => rankEntries(list))
    .map((ranked, order) => ({...ranked, order}))
    .sort((a, b) => a.rank - b.rank || a.order - b.order)
    .map(({entry}) => entry);
}

/**
 * How many checks have produced something across every hypothesis.
 *
 * A step counts as done once it has a result *or* an error — a check that broke
 * still ran, and the tally is "how much work stands behind this", not "how much
 * of it succeeded".
 */
function countCompletedChecks(
  projection: Pick<InvestigationOrchestration, 'hypotheses'>
): number {
  return projection.hypotheses.reduce(
    (total, hypothesis) =>
      total +
      (hypothesis.verificationSteps ?? []).filter(step => step.result || step.error)
        .length,
    0
  );
}

/**
 * The tally under a finished or finishing run: how many explanations were
 * weighed, and how much checking stands behind them.
 *
 * Absent until there is something to count, which is why the early running
 * states render without it rather than claiming "0 possible causes".
 */
function getMeta(
  projection: Pick<InvestigationOrchestration, 'hypotheses'>
): string | undefined {
  const causeCount = projection.hypotheses.length;
  if (causeCount === 0) {
    return undefined;
  }
  const checkCount = countCompletedChecks(projection);
  // Each half is translated; the bullet between them is punctuation, not a
  // string a translator has anything to do with.
  return [
    tn('%s possible cause', '%s possible causes', causeCount),
    tn('%s check completed', '%s checks completed', checkCount),
  ].join(' • ');
}

/**
 * The first error worth showing. The run-level list is the more specific of the
 * two — `report.error` is whatever stopped the write-up, which is only the
 * reason the run failed if nothing earlier did.
 */
function getFailureMessage(projection: InvestigationOrchestration): string | undefined {
  return projection.errors[0]?.message ?? projection.report.error?.message ?? undefined;
}

/**
 * When the run started working, on this browser's clock: its active time as of
 * the snapshot, counted back from when the snapshot arrived. Only differences on
 * each clock are used, so a browser whose clock disagrees with the server's
 * still counts the same time as the server does.
 */
function getStartTime(
  projection: InvestigationOrchestration,
  receivedAt: number | undefined
): Date | undefined {
  const activeTime = getInvestigationActiveTime(projection);
  if (!activeTime || receivedAt === undefined) {
    return undefined;
  }
  return new Date(receivedAt - activeTime.seconds * 1000);
}

/** The words for a running run; the tool calls and clock are added by the caller. */
export function getRunningCopy(
  projection: Pick<InvestigationOrchestration, 'phase' | 'hypotheses'>
): SeerStatusBlockContent {
  const causeCount = projection.hypotheses.length;

  switch (projection.phase) {
    case 'intake':
    case 'broad_scan':
      return {
        variant: 'running',
        title: t('Seer is gathering context'),
        description: t(
          'Comparing the signals around the problem to work out where to look. No input needed.'
        ),
        statusLabel: t('Running…'),
      };
    case 'planning':
      return {
        variant: 'running',
        title: t('Seer is looking for likely causes'),
        description: t(
          'Possible causes will appear here as Seer connects the evidence. No input needed.'
        ),
        statusLabel: t('Running…'),
      };
    case 'investigating':
    case 'judging':
      return {
        variant: 'running',
        // Before the hypotheses land there is no count to quote, and "found 0
        // possible causes" is worse than not saying it.
        title: causeCount
          ? tn(
              'Seer found %s possible cause and is checking for evidence',
              'Seer found %s possible causes and is checking for evidence',
              causeCount
            )
          : t('Seer is checking for evidence'),
        description: t(
          'Seer is checking for evidence to validate each possible cause. No input needed.'
        ),
        statusLabel: t('Running…'),
      };
    // The hypotheses are settled and the write-up is being assembled. Still the
    // running variant, but the chip says so — this is the part that ends with
    // the page changing under the viewer.
    case 'reporting':
    case 'metadata':
      return {
        variant: 'running',
        title: t('Seer is bringing the findings together'),
        meta: getMeta(projection),
        description: t(
          'Organizing the explanation, supporting evidence, and next steps. Your investigation will open automatically.'
        ),
        statusLabel: t('Synthesizing…'),
      };
    default:
      return {
        variant: 'running',
        title: t('Seer is investigating'),
        statusLabel: t('Running…'),
      };
  }
}

function getCompleteContent(
  projection: Pick<InvestigationOrchestration, 'hypotheses'>
): SeerStatusBlockContent {
  return {
    variant: 'complete',
    title: t('Your investigation is ready'),
    meta: getMeta(projection),
    description: t(
      'Findings, supporting evidence, and recommended next steps are ready.'
    ),
    statusLabel: t('Completed'),
  };
}

/**
 * The status block's content for a run, or `null` when there is nothing to say.
 *
 * `status` decides the variant and `phase` decides the words, which is why this
 * reads both: every in-flight phase shares one `processing` status, and every
 * stopped run shares the `completed`/`failed`/`cancelled` phases with its
 * status. Taking the variant from the status keeps the colour tied to whether
 * the viewer has to do anything.
 *
 * `receivedAt` is when this browser received the projection (the query's
 * `dataUpdatedAt`). A running block needs it to start its clock at the run's
 * start; without it the clock starts when the block appears.
 */
export function getSeerStatusBlock(
  projection: InvestigationOrchestration,
  receivedAt?: number
): SeerStatusBlockContent | null {
  if (projection.status === 'processing' && isOnlyNextStepPending(projection)) {
    return getCompleteContent(projection);
  }
  return statusContent(
    projection,
    projection.pendingInput?.prompt,
    getFailureMessage(projection),
    getToolActivity(projection),
    getStartTime(projection, receivedAt)
  );
}

export function getQueuedContent() {
  return {
    variant: 'running',
    title: t('Waiting for a worker'),
    showThinking: false,
    statusLabel: t('Queued'),
  } as const;
}

export function getWorkflowStatusBlock(report: WorkflowReport, receivedAt?: number) {
  const status = report.status ?? (report.active ? 'running' : 'succeeded');
  if (report.reportReady && status === 'running') {
    return getCompleteContent(report);
  }
  if (status === 'pending' || report.queued) {
    return getQueuedContent();
  }
  const startTime =
    receivedAt !== undefined && typeof report.elapsedSeconds === 'number'
      ? new Date(receivedAt - report.elapsedSeconds * 1000)
      : undefined;
  return statusContent(
    {
      status: status === 'succeeded' ? 'completed' : status,
      phase: report.phase ?? 'workflow',
      hypotheses: report.hypotheses,
    },
    undefined,
    report.error ?? undefined,
    report.currentActivity,
    startTime
  );
}

function statusContent(
  projection: Pick<InvestigationOrchestration, 'status' | 'phase' | 'hypotheses'>,
  prompt?: string,
  error?: string,
  toolActivity?: SeerStatusActivity[],
  startTime?: Date
): SeerStatusBlockContent {
  switch (projection.status) {
    // Stopped, but recoverably, and the only state that asks for something
    // back. The agent's own prompt is far more specific than anything that
    // could be written here, so it wins when present.
    case 'awaiting_input':
      return {
        variant: 'awaitingInput',
        title: t('Seer needs more information to continue'),
        description: prompt || t('Seer is waiting on input before it can carry on.'),
        statusLabel: t('Awaiting input'),
      };
    case 'failed':
      return {
        variant: 'failed',
        title: t("Seer couldn't finish this investigation"),
        description: error ?? t('Checks that had already finished are saved.'),
        statusLabel: t('Failed'),
      };
    case 'cancelled':
      return {
        variant: 'cancelled',
        title: t('This investigation was stopped'),
        description: t('Checks that had already finished are saved.'),
        statusLabel: t('Cancelled'),
      };
    case 'completed':
      return getCompleteContent(projection);
    default:
      return {...getRunningCopy(projection), toolActivity, startTime};
  }
}
