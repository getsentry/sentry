import type {ComponentType} from 'react';
import {IconIssues} from '@sentry/icons/issues';
import {IconSeer} from '@sentry/icons/seer';
import type {SVGIconProps} from '@sentry/icons/svgIcon';
import {parseAsStringLiteral} from 'nuqs';

import {t} from 'sentry/locale';

import {
  DEFAULT_INBOX_RECIPIENT,
  INBOX_EVENT_TYPES,
  INBOX_SUBJECT_TYPES,
  type InboxEventType,
  type InboxSubjectType,
} from './types';
import type {InboxFilters} from './useInboxFilters';

interface InboxSubjectConfig {
  icon: ComponentType<SVGIconProps>;
  label: string;
}

export const INBOX_SUBJECT_CONFIG: Record<InboxSubjectType, InboxSubjectConfig> = {
  issue: {icon: IconIssues, label: t('Issue')},
  notebook: {icon: IconSeer, label: t('Investigation')},
};

export const inboxIssueTabParser = parseAsStringLiteral(['overview', 'telemetry'])
  .withDefault('overview')
  .withOptions({history: 'push'});

export const INBOX_EVENT_GROUP = {
  'issue.user_assigned': 'assignedOrAdded',
  'issue.team_assigned': 'assignedOrAdded',
  'issue.user_mentioned': 'mentioned',
  'issue.team_mentioned': 'mentioned',
  'issue.user_pr_ready_for_review': 'prReady',
  'issue.team_pr_ready_for_review': 'prReady',
  'notebook.completed': 'completed',
  'notebook.user_mentioned': 'mentioned',
  'notebook.team_mentioned': 'mentioned',
  'notebook.participant_added': 'assignedOrAdded',
} as const satisfies Record<InboxEventType, string>;

export function hasInboxFilters(filters: InboxFilters) {
  return (
    filters.archived ||
    filters.subjectType.length !== INBOX_SUBJECT_TYPES.length ||
    filters.eventType.length !== INBOX_EVENT_TYPES.length ||
    filters.recipient !== DEFAULT_INBOX_RECIPIENT ||
    filters.status === 'unread'
  );
}
