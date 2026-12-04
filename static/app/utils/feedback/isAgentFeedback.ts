import type {Event} from 'sentry/types/event';

import type {FeedbackIssue, FeedbackIssueListItem} from './types';

export function isAgentFeedback(
  issue: FeedbackIssue | FeedbackIssueListItem,
  event?: Event
): boolean {
  return (event?.contexts.feedback?.source ?? issue.metadata.source) === 'mcp_agent';
}
