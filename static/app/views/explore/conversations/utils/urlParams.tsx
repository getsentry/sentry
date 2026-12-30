import {
  EXPLORE_AGENTS_SUB_PATH,
  CONVERSATIONS_DETAIL_SUB_PATH,
} from 'sentry/utils/url/conversationPathnames';
import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';
import type {DetailTab} from 'sentry/views/explore/conversations/components/conversationSpanDetail';

import type {MessageBubble} from './conversationMessages';

type Timestamp = number | string | null | undefined;

interface ConversationUrlParams {
  /**
   * Tab to open in the selected span's detail panel.
   */
  detailTab?: DetailTab;
  /**
   * End of the conversation's time window, as epoch millis or a parseable date
   * string. The detail view pads the window itself.
   */
  end?: Timestamp;
  /**
   * Message bubble to highlight for the selected span.
   */
  message?: MessageBubble;
  projects?: ReadonlyArray<number | string>;
  referrer?: string;
  /**
   * Span to select in the transcript.
   */
  spanId?: string;
  start?: Timestamp;
}

interface ConversationDetailUrlOptions extends ConversationUrlParams {
  conversationId: number | string;
}

function getConversationDetailPath(
  organizationSlug: string,
  conversationId: number | string
): string {
  return `/organizations/${organizationSlug}/explore/${EXPLORE_AGENTS_SUB_PATH}/${CONVERSATIONS_DETAIL_SUB_PATH}/${encodeURIComponent(conversationId)}/`;
}

function toIsoString(timestamp: Timestamp): string | undefined {
  if (!timestamp) {
    return undefined;
  }
  const date = new Date(timestamp);
  return Number.isNaN(date.getTime()) ? undefined : date.toISOString();
}

function withQuery(
  path: string,
  {start, end, projects, spanId, message, detailTab, referrer}: ConversationUrlParams = {}
): string {
  const params = new URLSearchParams();
  const startIso = toIsoString(start);
  if (startIso) {
    params.set('start', startIso);
  }
  const endIso = toIsoString(end);
  if (endIso) {
    params.set('end', endIso);
  }
  for (const project of projects ?? []) {
    params.append('project', String(project));
  }
  if (spanId) {
    params.set('spanId', spanId);
  }
  if (message) {
    params.set('message', message);
  }
  if (detailTab) {
    params.set('detailTab', detailTab);
  }
  if (referrer) {
    params.set('referrer', referrer);
  }
  const qs = params.toString();
  return qs ? `${path}?${qs}` : path;
}

/**
 * Returns the in-app path to a conversation's detail view.
 */
export function getConversationDetailUrl(
  organizationSlug: string,
  {conversationId, ...params}: ConversationDetailUrlOptions
): string {
  return normalizeUrl(
    withQuery(getConversationDetailPath(organizationSlug, conversationId), params)
  );
}

/**
 * Returns the in-app path to the conversations list, filtered by a search.
 */
export function getConversationsListUrl(
  organizationSlug: string,
  {query, ...params}: Omit<ConversationUrlParams, 'spanId'> & {query: string}
): string {
  const path = withQuery(
    `/organizations/${organizationSlug}/explore/${EXPLORE_AGENTS_SUB_PATH}/`,
    params
  );
  const search = new URLSearchParams({query, table: 'conversations'}).toString();
  return normalizeUrl(`${path}${path.includes('?') ? '&' : '?'}${search}`);
}

/**
 * Returns a conversation URL for external use, e.g. telemetry tagging.
 * Uses an org redirect to the production sentry.io URL.
 * Do not use this for in-app navigation links.
 */
export function getConversationsUrlForExternalUse(
  organizationSlug: string,
  conversationId: number | string,
  params?: ConversationUrlParams
): string {
  return `https://sentry.io${withQuery(getConversationDetailPath(organizationSlug, conversationId), params)}`;
}
