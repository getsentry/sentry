import type {Event} from 'sentry/types/event';

export function isAgentFeedback(event: Event | undefined): boolean {
  return event?.contexts.feedback?.source === 'mcp_agent';
}
