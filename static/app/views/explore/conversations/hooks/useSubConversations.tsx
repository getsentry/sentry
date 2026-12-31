import {useMemo, useState} from 'react';
import {skipToken, useQuery} from '@tanstack/react-query';

import {apiOptions, selectJsonWithHeaders} from 'sentry/utils/api/apiOptions';
import {parseLinkHeader} from 'sentry/utils/parseLinkHeader';
import {useOrganization} from 'sentry/utils/useOrganization';
import {getSubConversationsQuery} from 'sentry/views/explore/conversations/utils/conversationTree';

import {getPaddedConversationWindow} from './useConversation';
import type {Conversation} from './useConversations';

/** The most sub-conversations a transcript shows; the rest are a link away. */
const SUB_CONVERSATIONS_LIMIT = 100;

interface UseSubConversationsOptions {
  /** The open conversation's time window, in milliseconds. */
  endTimestamp: number | undefined;
  /** The open conversation's project. Sub-conversations are only looked up there. */
  projectId: number | undefined;
  startTimestamp: number | undefined;
  /**
   * The open conversation's `gen_ai.conversation.tree`. A conversation without one
   * isn't in a tree, so it has no sub-conversations to look up.
   */
  tree: string | undefined;
}

/**
 * Looks up the direct sub-conversations of the open conversation, within its own
 * project and time window. They are ordered by start time.
 */
export function useSubConversations({
  tree,
  projectId,
  startTimestamp,
  endTimestamp,
}: UseSubConversationsOptions) {
  const organization = useOrganization();
  // Fixed for the hook's lifetime so the retention clamp can't change the query key.
  const [now] = useState(Date.now);
  const query = tree ? getSubConversationsQuery(tree) : undefined;
  const timeWindow =
    startTimestamp && endTimestamp
      ? getPaddedConversationWindow(startTimestamp, endTimestamp, now)
      : undefined;
  const isEnabled = Boolean(query && projectId !== undefined && timeWindow);

  const {data, isPending, isError, refetch} = useQuery({
    ...apiOptions.as<Conversation[]>()(
      '/organizations/$organizationIdOrSlug/agents/conversations/',
      {
        path: isEnabled ? {organizationIdOrSlug: organization.slug} : skipToken,
        query: {
          query,
          project: projectId === undefined ? [] : [projectId],
          per_page: SUB_CONVERSATIONS_LIMIT,
          // The only sort the list endpoint can serve without grouping every
          // conversation in scope. They're ordered by start time below.
          sort: ['conversation.conversationId'],
          ...timeWindow,
        },
        staleTime: 60_000,
      }
    ),
    select: selectJsonWithHeaders,
  });

  const subConversations = useMemo(
    () => (data?.json ?? []).toSorted((a, b) => a.startTimestamp - b.startTimestamp),
    [data]
  );
  const hasMore = Boolean(parseLinkHeader(data?.headers.Link ?? null).next?.results);

  return {
    subConversations,
    hasMore,
    isError,
    isLoading: isEnabled && isPending,
    refetch,
    /** The search and window that found them, to show them all in the list. */
    search: isEnabled && query && timeWindow ? {query, ...timeWindow} : null,
  };
}
