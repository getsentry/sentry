import {t, tn} from 'sentry/locale';
import type {WorkflowReport} from 'sentry/views/investigations/types';

import type {SeerStatusBlockVariant} from './seerStatusBlock';
import type {SeerStatusActivity} from './statusActivity';

type SeerStatusBlockContent = {
  statusLabel: string;
  title: string;
  variant: SeerStatusBlockVariant;
  description?: string;
  meta?: string;
  showThinking?: boolean;
  startTime?: Date;
  toolActivity?: SeerStatusActivity[];
};

/**
 * How many checks have produced something across every hypothesis.
 *
 * A step counts as done once it has a result *or* an error — a check that broke
 * still ran, and the tally is "how much work stands behind this", not "how much
 * of it succeeded".
 */
function countCompletedChecks(report: WorkflowReport): number {
  return report.hypotheses.reduce(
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
function getMeta(report: WorkflowReport): string | undefined {
  const causeCount = report.hypotheses.length;
  if (causeCount === 0) {
    return undefined;
  }
  const checkCount = countCompletedChecks(report);
  // Each half is translated; the bullet between them is punctuation, not a
  // string a translator has anything to do with.
  return [
    tn('%s possible cause', '%s possible causes', causeCount),
    tn('%s check completed', '%s checks completed', checkCount),
  ].join(' • ');
}

/** The words for a running run; the tool calls and clock are added by the caller. */
function getRunningCopy(report: WorkflowReport): SeerStatusBlockContent {
  const causeCount = report.hypotheses.length;

  switch (report.phase) {
    case 'broad_scan':
      return {
        variant: 'running',
        title: t('Seer is gathering context'),
        description: t(
          'Comparing the signals around the problem to work out where to look. No input needed.'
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
        meta: getMeta(report),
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

function getCompleteContent(report: WorkflowReport): SeerStatusBlockContent {
  return {
    variant: 'complete',
    title: t('Your investigation is ready'),
    meta: getMeta(report),
    description: t(
      'Findings, supporting evidence, and recommended next steps are ready.'
    ),
    statusLabel: t('Completed'),
  };
}

function getQueuedContent() {
  return {
    variant: 'running',
    title: t('Waiting for a worker'),
    showThinking: false,
    statusLabel: t('Queued'),
  } as const;
}

/**
 * The status block's content for a run. `receivedAt` is when this browser received the
 * report; without it, a running block's clock starts when the block appears.
 */
export function getWorkflowStatusBlock(
  report: WorkflowReport,
  receivedAt?: number
): SeerStatusBlockContent {
  const status = report.status ?? (report.active ? 'running' : 'succeeded');
  if (report.reportReady && status === 'running') {
    return getCompleteContent(report);
  }
  if (status === 'pending' || report.queued) {
    return getQueuedContent();
  }
  switch (status) {
    // Stopped, but recoverably, and the only state that asks for something back.
    case 'awaiting_input':
      return {
        variant: 'awaitingInput',
        title: t('Seer needs more information to continue'),
        description: t('Seer is waiting on input before it can carry on.'),
        statusLabel: t('Awaiting input'),
      };
    case 'failed':
      return {
        variant: 'failed',
        title: t("Seer couldn't finish this investigation"),
        description: report.error ?? t('Checks that had already finished are saved.'),
        statusLabel: t('Failed'),
      };
    case 'cancelled':
      return {
        variant: 'cancelled',
        title: t('This investigation was stopped'),
        description: t('Checks that had already finished are saved.'),
        statusLabel: t('Cancelled'),
      };
    case 'succeeded':
      return getCompleteContent(report);
    default:
      return {
        ...getRunningCopy(report),
        toolActivity: report.currentActivity,
        startTime:
          receivedAt !== undefined && typeof report.elapsedSeconds === 'number'
            ? new Date(receivedAt - report.elapsedSeconds * 1000)
            : undefined,
      };
  }
}
