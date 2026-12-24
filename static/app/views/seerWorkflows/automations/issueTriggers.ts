import {t} from 'sentry/locale';

export const ISSUE_TRIGGERS = [
  'issue.created',
  'issue.resolved',
  'issue.unresolved',
  'issue.escalated',
] as const;

export type IssueTrigger = (typeof ISSUE_TRIGGERS)[number];

export const ISSUE_TRIGGER_LABELS: Record<IssueTrigger, string> = {
  'issue.created': t('A new issue is created'),
  'issue.resolved': t('An issue is resolved'),
  'issue.unresolved': t('A resolved issue becomes unresolved'),
  'issue.escalated': t('An issue escalates'),
};
