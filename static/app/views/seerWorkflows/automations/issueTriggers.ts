import {t} from 'sentry/locale';

export const ISSUE_TRIGGERS = [
  'issue.created',
  'issue.resolved',
  'issue.unresolved',
  'seer.root_cause_completed',
  'seer.solution_completed',
  'seer.coding_completed',
  'seer.pr_ready_for_review',
] as const;

export type IssueTrigger = (typeof ISSUE_TRIGGERS)[number];

export const ISSUE_TRIGGER_LABELS: Record<IssueTrigger, string> = {
  'issue.created': t('A new issue is created'),
  'issue.resolved': t('An issue is resolved'),
  'issue.unresolved': t('An issue regresses or escalates'),
  'seer.root_cause_completed': t('Seer finds a root cause'),
  'seer.solution_completed': t('Seer plans a solution'),
  'seer.coding_completed': t('Seer finishes code changes'),
  'seer.pr_ready_for_review': t('A Seer pull request is ready for review'),
};
