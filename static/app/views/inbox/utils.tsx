import type {ComponentType} from 'react';
import {IconIssues} from '@sentry/icons/issues';
import {IconSeer} from '@sentry/icons/seer';
import type {SVGIconProps} from '@sentry/icons/svgIcon';

import {t} from 'sentry/locale';

import type {
  InboxEventType,
  InboxFilters,
  InboxRecipient,
  InboxSubjectType,
} from './types';

interface InboxSubjectConfig {
  icon: ComponentType<SVGIconProps>;
  label: string;
}

export const INBOX_SUBJECT_CONFIG: Record<InboxSubjectType, InboxSubjectConfig> = {
  issue: {icon: IconIssues, label: t('Issue')},
  notebook: {icon: IconSeer, label: t('Investigation')},
};

export const INBOX_EVENT_GROUP_LABELS = {
  assignedOrAdded: t('Assigned or added'),
  mentioned: t('Mentioned'),
  completed: t('Completed'),
  prReady: t('PR ready'),
};

interface InboxEventTypeConfig {
  filterGroup: keyof typeof INBOX_EVENT_GROUP_LABELS;
  subjectType: InboxSubjectType;
}

export const INBOX_EVENT_TYPE_CONFIG: Record<InboxEventType, InboxEventTypeConfig> = {
  'issue.user_assigned': {subjectType: 'issue', filterGroup: 'assignedOrAdded'},
  'issue.team_assigned': {subjectType: 'issue', filterGroup: 'assignedOrAdded'},
  'issue.user_mentioned': {subjectType: 'issue', filterGroup: 'mentioned'},
  'issue.team_mentioned': {subjectType: 'issue', filterGroup: 'mentioned'},
  'issue.pr_ready_for_review': {subjectType: 'issue', filterGroup: 'prReady'},
  'notebook.completed': {subjectType: 'notebook', filterGroup: 'completed'},
  'notebook.user_mentioned': {subjectType: 'notebook', filterGroup: 'mentioned'},
  'notebook.team_mentioned': {subjectType: 'notebook', filterGroup: 'mentioned'},
  'notebook.participant_added': {subjectType: 'notebook', filterGroup: 'assignedOrAdded'},
};

export const INBOX_RECIPIENT_LABELS: Record<InboxRecipient, string> = {
  team: t('Team'),
  user: t('User'),
};

export function hasInboxFilters(filters: InboxFilters) {
  return (
    filters.subjectType.length > 0 ||
    filters.eventType.length > 0 ||
    filters.recipient.length > 0
  );
}
