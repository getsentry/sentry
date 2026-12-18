/**
 * `gen_ai.conversation.tree` links a conversation to the ones it belongs to: the
 * conversation IDs from the root conversation down to the current one, joined by
 * `~`. Inside an ID, `%` and `~` are written as `%25` and `%7E`.
 */
const TREE_DELIMITER = '~';

export interface ConversationTree {
  /** IDs of the conversations above this one, from the root down to its parent. */
  ancestorIds: string[];
  /** The raw tree, as recorded on the spans. */
  tree: string;
}

function decodeSegment(segment: string): string {
  // Also accepts IDs encoded with `encodeURIComponent`, which escapes more than
  // `%` and `~` but decodes to the same ID.
  try {
    return decodeURIComponent(segment);
  } catch {
    return segment;
  }
}

/**
 * Reads a conversation's tree. Returns null when there is none or it doesn't end
 * with the conversation's own ID, since its parent and children can't be trusted.
 */
export function parseConversationTree(
  tree: string | null | undefined,
  conversationId: string
): ConversationTree | null {
  if (!tree) {
    return null;
  }
  const ids = tree.split(TREE_DELIMITER).map(decodeSegment);
  if (ids.some(id => id === '') || ids.at(-1) !== conversationId) {
    return null;
  }
  return {tree, ancestorIds: ids.slice(0, -1)};
}

/**
 * Search for the direct sub-conversations of the conversation with this tree. The
 * list endpoint runs it with a span filter on the tree prefix, so it stays cheap.
 */
export function getSubConversationsQuery(tree: string): string {
  // Backslashes, wildcards and quotes in the tree must match literally.
  const value = tree.replace(/[\\*"]/g, '\\$&');
  return `gen_ai.conversation.tree:"${value}${TREE_DELIMITER}*" !gen_ai.conversation.tree:"${value}${TREE_DELIMITER}*${TREE_DELIMITER}*"`;
}
