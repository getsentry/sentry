import {
  mutationOptions,
  skipToken,
  type InfiniteData,
  type QueryClient,
} from '@tanstack/react-query';

import type {Organization} from 'sentry/types/organization';
import type {ApiResponse} from 'sentry/utils/api/apiFetch';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';

import {
  INBOX_EVENT_TYPES,
  INBOX_RECIPIENTS,
  INBOX_SUBJECT_TYPES,
  type InboxItem,
  type InboxSubjectRef,
} from './types';
import type {InboxFilters} from './useInboxFilters';

const INBOX_ITEMS_PER_PAGE = 25;

type InboxUpdate =
  | {archived: boolean; isRead: boolean; target: InboxSubjectRef | string[]}
  | {archived: boolean; isRead: true; target: 'all'}
  | {isArchived: boolean; target: string[]}
  | {isArchived: true; target: 'all-read'};

type InboxListData = InfiniteData<ApiResponse<InboxItem[]>>;

function shouldFetchInboxItems(filters: InboxFilters) {
  return (
    filters.eventType.length > 0 &&
    filters.subjectType.length > 0 &&
    filters.recipient.length > 0
  );
}

function getInboxFilterQuery(filters: InboxFilters) {
  return {
    ...(filters.subjectType.length !== INBOX_SUBJECT_TYPES.length && {
      subject_type: filters.subjectType,
    }),
    ...(filters.eventType.length !== INBOX_EVENT_TYPES.length && {
      event_type: filters.eventType,
    }),
    ...(filters.recipient.length !== INBOX_RECIPIENTS.length && {
      recipient: filters.recipient,
    }),
    ...(filters.status === 'unread' && {is_read: 'false'}),
  };
}

export function inboxUnreadCountApiOptions(
  organization: Organization,
  filters: InboxFilters
) {
  return {
    ...apiOptions.as<{count: number}>()(
      '/organizations/$organizationIdOrSlug/inbox/count/',
      {
        path: shouldFetchInboxItems(filters)
          ? {organizationIdOrSlug: organization.slug}
          : skipToken,
        query: getInboxFilterQuery({...filters, status: 'unread'}),
        staleTime: 0,
      }
    ),
    refetchOnWindowFocus: 'always' as const,
  };
}

export function inboxItemsApiOptions(organization: Organization, filters: InboxFilters) {
  return {
    ...apiOptions.asInfinite<InboxItem[]>()(
      '/organizations/$organizationIdOrSlug/inbox/',
      {
        path: {organizationIdOrSlug: organization.slug},
        query: {
          per_page: INBOX_ITEMS_PER_PAGE,
          ...(filters.archived && {is_archived: 'true'}),
          ...getInboxFilterQuery(filters),
        },
        staleTime: 30_000,
      }
    ),
    enabled: shouldFetchInboxItems(filters),
    refetchOnWindowFocus: 'always' as const,
  };
}

function getTargetQuery(target: InboxUpdate['target']) {
  if (target === 'all') {
    return {};
  }
  if (target === 'all-read') {
    return {is_read: 'true'};
  }
  if (!Array.isArray(target)) {
    return {subject_type: [target.type], subject_id: target.id};
  }
  // Empty arrays are omitted from the query string, which would target the entire inbox.
  if (target.length === 0) {
    throw new Error('Expected at least one inbox item ID');
  }
  return {id: target};
}

function getItemMatcher(target: InboxUpdate['target']): (item: InboxItem) => boolean {
  if (target === 'all') {
    return () => true;
  }
  if (target === 'all-read') {
    return item => !item.isUnread;
  }
  if (Array.isArray(target)) {
    const ids = new Set(target);
    return item => ids.has(item.id);
  }
  return item => item.subject.type === target.type && item.subject.id === target.id;
}

function applyReadState(item: InboxItem, isRead: boolean): InboxItem {
  return {
    ...item,
    isUnread: !isRead,
    // The API clears the read timestamp when marking unread, so every event becomes unread
    unreadEventCount: isRead ? 0 : item.eventCount,
    lastReadAt: isRead ? new Date().toISOString() : null,
    latestEvent: {...item.latestEvent, isUnread: !isRead},
  };
}

export function updateInboxItemsMutationOptions({
  organization,
  queryClient,
}: {
  organization: Organization;
  queryClient: QueryClient;
}) {
  const path = {organizationIdOrSlug: organization.slug};
  const lists = apiOptions.queryFilter('/organizations/$organizationIdOrSlug/inbox/', {
    path,
    infinite: true,
  });
  const counts = apiOptions.queryFilter(
    '/organizations/$organizationIdOrSlug/inbox/count/',
    {path}
  );
  const mutationKey = ['inbox-updates', organization.id];

  return mutationOptions({
    mutationKey,
    // Archiving all read items depends on read-state updates already in flight.
    scope: {id: `inbox-updates:${organization.id}`},
    mutationFn: (update: InboxUpdate) =>
      fetchMutation<{updatedCount: number}>({
        method: 'PUT',
        url: getApiUrl('/organizations/$organizationIdOrSlug/inbox/', {path}),
        options: {
          query: {
            ...getTargetQuery(update.target),
            ...('isRead' in update && update.archived && {is_archived: 'true'}),
          },
        },
        data:
          'isRead' in update ? {isRead: update.isRead} : {isArchived: update.isArchived},
      }),
    onMutate: async update => {
      await queryClient.cancelQueries(lists);
      const fromArchive = 'isRead' in update ? update.archived : !update.isArchived;
      const matches = getItemMatcher(update.target);

      function updateItem(item: InboxItem): InboxItem | InboxItem[] {
        if (item.isArchived !== fromArchive || !matches(item)) {
          return item;
        }
        return 'isRead' in update ? applyReadState(item, update.isRead) : [];
      }

      queryClient.setQueriesData<InboxListData>(lists, previous => {
        if (!previous) {
          return previous;
        }
        return {
          ...previous,
          pages: previous.pages.map(page => ({
            ...page,
            json: page.json.flatMap(updateItem),
          })),
        };
      });
    },
    onSettled: () => {
      // Wait for queued updates so a refetch doesn't overwrite a later optimistic edit.
      if (queryClient.isMutating({mutationKey}) > 1) {
        return;
      }
      queryClient.invalidateQueries(lists);
      queryClient.invalidateQueries(counts);
    },
  });
}
