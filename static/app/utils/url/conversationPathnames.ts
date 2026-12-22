import {normalizeUrl} from './normalizeUrl';

/** Landing (list) view: `/explore/agents/`. */
export const EXPLORE_AGENTS_SUB_PATH = 'agents';
/** Detail view segment nested under the landing path: `/explore/agents/conversations/:id/`. */
export const CONVERSATIONS_DETAIL_SUB_PATH = 'conversations';

/**
 * `getConversationDetailUrl` needs a full `Conversation` row, which an embed
 * never has -- the tag carries an id and, at best, the conversation's first and
 * last span timestamps. Build the same path from those instead.
 */
export function getConversationHref(
  data: {
    id: string;
    end?: string;
    projects?: Array<string | number>;
    spanId?: string;
    start?: string;
  },
  organizationSlug: string,
  referrer = 'seer-conversation-embed'
): string {
  const basePath = `/organizations/${organizationSlug}/explore/${EXPLORE_AGENTS_SUB_PATH}/${CONVERSATIONS_DETAIL_SUB_PATH}/${encodeURIComponent(data.id)}/`;

  const params = new URLSearchParams();
  if (data.start) {
    params.set('start', new Date(Date.parse(data.start)).toISOString());
  }
  if (data.end) {
    params.set('end', new Date(Date.parse(data.end)).toISOString());
  }
  for (const project of data.projects ?? []) {
    params.append('project', String(project));
  }
  if (data.spanId) {
    params.set('spanId', data.spanId);
  }
  params.set('referrer', referrer);

  return normalizeUrl(`${basePath}?${params.toString()}`);
}
