import {Fragment, useEffect, useRef} from 'react';
import {Navigate, Outlet, useMatches} from 'react-router';
import {useTheme} from '@emotion/react';
import {IconArrow} from '@sentry/icons/arrow';
import {IconChevron} from '@sentry/icons/chevron';
import {
  useInfiniteQuery,
  useMutation,
  useQueryClient,
  type UseInfiniteQueryResult,
} from '@tanstack/react-query';

import {FeatureBadge} from '@sentry/scraps/badge';
import {Button, LinkButton} from '@sentry/scraps/button';
import {EmptyState} from '@sentry/scraps/emptyState';
import {Container, Flex, Stack, useResponsivePropValue} from '@sentry/scraps/layout';
import {SplitPanel} from '@sentry/scraps/splitPanel';

import {AnalyticsArea} from 'sentry/components/analyticsArea';
import {NotFound} from 'sentry/components/errors/notFound';
import {LoadingError} from 'sentry/components/loadingError';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {t} from 'sentry/locale';
import {parseQueryKey} from 'sentry/utils/api/apiQueryKey';
import {ListItemCheckboxProvider} from 'sentry/utils/list/useListItemCheckboxState';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useSyncedLocalStorageState} from 'sentry/utils/useSyncedLocalStorageState';
import {TopBar} from 'sentry/views/navigation/topBar';

import {inboxItemsApiOptions, updateInboxItemsMutationOptions} from './inboxApiOptions';
import {InboxItemList} from './inboxItemList';
import {InboxListHeader} from './inboxListHeader';
import {INBOX_SUBJECT_TYPES, type InboxItem, type InboxSubjectRef} from './types';
import {
  useInboxFilters,
  useInboxFilterSearch,
  type InboxFilters,
  type SetInboxFilters,
} from './useInboxFilters';
import {hasInboxFilters} from './utils';

const INBOX_LIST_SIZE_STORAGE_KEY = 'universal-inbox-list-size';
const INBOX_LIST_DEFAULT_SIZE = 480;
const INBOX_LIST_MIN_SIZE = 320;
const INBOX_LIST_MAX_SIZE = 640;

interface UseMarkInboxItemReadOnViewOptions {
  isPending: boolean;
  item: InboxItem | undefined;
  subject: InboxSubjectRef | null;
}

function useMarkInboxItemReadOnView({
  subject,
  item,
  isPending,
}: UseMarkInboxItemReadOnViewOptions) {
  const organization = useOrganization();
  const queryClient = useQueryClient();
  const {mutate: updateInboxItems} = useMutation(
    updateInboxItemsMutationOptions({organization, queryClient})
  );
  // Last activity seen during the current visit, so a failed request is not retried
  // in a loop. Undefined means it was marked before its item was loaded.
  const attemptedRef = useRef<{
    lastActivityAt: string | undefined;
    subjectKey: string;
  } | null>(null);

  const isUnread = item?.isUnread;
  const lastActivityAt = item?.lastActivityAt;

  useEffect(() => {
    const subjectKey = subject ? `${subject.type}:${subject.id}` : null;
    if (attemptedRef.current?.subjectKey !== subjectKey) {
      attemptedRef.current = null;
    }
    if (!subject || !subjectKey || isPending || (!item && attemptedRef.current)) {
      return;
    }
    const attemptedActivity = attemptedRef.current?.lastActivityAt;
    const alreadyAttempted =
      attemptedRef.current !== null &&
      (attemptedActivity === undefined || attemptedActivity === lastActivityAt);

    attemptedRef.current = {subjectKey, lastActivityAt};
    // Remember already-read items too, so explicitly marking the open item unread
    // does not immediately mark it read again without new activity.
    if (!alreadyAttempted && isUnread !== false) {
      updateInboxItems({subject, update: {isRead: true}});
    }
  }, [subject, item, isPending, isUnread, lastActivityAt, updateInboxItems]);
}

interface InboxListProps {
  filters: InboxFilters;
  selectedSubject: InboxSubjectRef | null;
  setFilters: SetInboxFilters;
}

function InboxList({filters, setFilters, selectedSubject}: InboxListProps) {
  const organization = useOrganization();
  const scrollContainerRef = useRef<HTMLDivElement>(null);
  const queryOptions = inboxItemsApiOptions(organization, filters);
  const query = useInfiniteQuery(queryOptions);
  const items =
    query.data?.pages.flatMap(page =>
      filters.status === 'unread' ? page.json.filter(item => item.isUnread) : page.json
    ) ?? [];

  const selectedItem = selectedSubject
    ? items.find(
        item =>
          item.subject.type === selectedSubject.type &&
          item.subject.id === selectedSubject.id
      )
    : undefined;
  useMarkInboxItemReadOnView({
    subject: selectedSubject,
    item: selectedItem,
    isPending: query.isEnabled && query.isPending,
  });

  return (
    <ListItemCheckboxProvider
      hits={items.length}
      knownIds={items.map(item => item.id)}
      endpointOptions={parseQueryKey(queryOptions.queryKey).options}
    >
      <InboxListHeader filters={filters} setFilters={setFilters} />
      <Container ref={scrollContainerRef} flex={1} overflowY="auto" minHeight={0}>
        <InboxListBody
          scrollContainerRef={scrollContainerRef}
          query={query}
          items={items}
          filters={filters}
          onClearFilters={() => void setFilters(null)}
          selectedItemId={selectedItem?.id ?? null}
        />
      </Container>
    </ListItemCheckboxProvider>
  );
}

interface InboxListBodyProps {
  filters: InboxFilters;
  items: InboxItem[];
  onClearFilters: () => void;
  query: UseInfiniteQueryResult;
  scrollContainerRef: React.RefObject<HTMLDivElement | null>;
  selectedItemId: string | null;
}

function InboxListBody({
  query,
  scrollContainerRef,
  items,
  filters,
  onClearFilters,
  selectedItemId,
}: InboxListBodyProps) {
  const {
    data,
    isPending,
    isError,
    refetch,
    hasNextPage,
    fetchNextPage,
    isFetching,
    isFetchingNextPage,
    isFetchNextPageError,
  } = query;
  const loadMoreRef = useRef<HTMLDivElement>(null);

  // Recheck the footer after each page, even if the fetch finished between renders.
  useEffect(() => {
    const footer = loadMoreRef.current;
    if (
      !footer ||
      !data ||
      isFetching ||
      isFetchNextPageError ||
      !('IntersectionObserver' in window)
    ) {
      return;
    }

    const observer = new IntersectionObserver(
      ([entry]) => {
        if (entry?.isIntersecting) {
          void fetchNextPage({cancelRefetch: false});
        }
      },
      {root: scrollContainerRef.current, rootMargin: '0px 0px 200px'}
    );
    observer.observe(footer);
    return () => observer.disconnect();
  }, [data, isFetching, isFetchNextPageError, fetchNextPage, scrollContainerRef]);

  if (isError && !isFetchNextPageError && items.length === 0) {
    return <LoadingError onRetry={refetch} />;
  }

  // Loaded pages can be emptied by removals while later pages still have items
  if ((!isPending || !query.isEnabled) && items.length === 0 && !hasNextPage) {
    return hasInboxFilters(filters) ? (
      <EmptyState
        padding="2xl"
        title={t('No items match these filters')}
        action={
          <Button size="sm" onClick={onClearFilters}>
            {t('Clear filters')}
          </Button>
        }
      />
    ) : (
      <EmptyState
        padding="2xl"
        title={t('Your inbox is empty')}
        description={t('Assignments, mentions and other updates will show up here.')}
      />
    );
  }

  return (
    <Fragment>
      <InboxItemList
        items={items}
        selectedItemId={selectedItemId}
        filters={filters}
        isLoading={isPending || isFetchingNextPage}
      />
      {hasNextPage && (
        <Flex ref={loadMoreRef} justify="center" padding="md xl">
          {isFetchNextPageError ? (
            <LoadingError
              message={t('Unable to load more inbox items.')}
              onRetry={() => void fetchNextPage({cancelRefetch: false})}
            />
          ) : (
            <Button
              size="sm"
              busy={isFetchingNextPage}
              onClick={() => void fetchNextPage({cancelRefetch: false})}
              icon={<IconChevron direction="down" />}
            >
              {t('Show more')}
            </Button>
          )}
        </Flex>
      )}
    </Fragment>
  );
}

function InboxContent() {
  const {filters, setFilters, restoreLocation} = useInboxFilters();
  const filterSearch = useInboxFilterSearch(filters);
  const previewMatch = useMatches().at(-1);
  const handle = previewMatch?.handle;
  const subjectType =
    handle && typeof handle === 'object' && 'inboxSubjectType' in handle
      ? INBOX_SUBJECT_TYPES.find(type => type === handle.inboxSubjectType)
      : undefined;
  const subjectId = previewMatch?.params.id;
  const selectedSubject =
    subjectType && subjectId ? {type: subjectType, id: subjectId} : null;
  const organization = useOrganization();
  const theme = useTheme();
  // On narrow screens, the split view turns into separate list and details views
  const isSplitView = useResponsivePropValue({zero: false, '4xl': true});
  const [storedSize, setStoredSize] = useSyncedLocalStorageState(
    INBOX_LIST_SIZE_STORAGE_KEY,
    INBOX_LIST_DEFAULT_SIZE
  );

  if (restoreLocation) {
    return <Navigate replace to={restoreLocation} state={restoreLocation.state} />;
  }

  const list = (
    <Stack
      as="section"
      aria-label={t('Inbox items')}
      background="primary"
      flex={1}
      minWidth={0}
      minHeight={0}
      // Stays mounted while hidden so its loaded pages and checkbox state are kept.
      display={selectedSubject && !isSplitView ? 'none' : 'flex'}
    >
      <InboxList
        filters={filters}
        setFilters={setFilters}
        selectedSubject={selectedSubject}
      />
    </Stack>
  );

  const preview = (
    <Stack
      as="section"
      aria-label={t('Inbox item preview')}
      flex={1}
      minWidth={0}
      minHeight={0}
      display={selectedSubject || isSplitView ? 'flex' : 'none'}
    >
      {selectedSubject && !isSplitView && (
        <Flex
          align="center"
          padding="md xl"
          minHeight={theme.form.sm.height}
          borderBottomColor="primary"
          flexShrink={0}
        >
          <LinkButton
            size="xs"
            variant="link"
            icon={<IconArrow direction="left" />}
            to={{
              pathname: `/organizations/${organization.slug}/inbox/`,
              search: filterSearch,
            }}
          >
            {t('Back to inbox')}
          </LinkButton>
        </Flex>
      )}
      {/* Keyed so that selecting another item starts the preview scrolled to the top */}
      <Stack
        key={selectedSubject ? `${subjectType}:${subjectId}` : undefined}
        flex={1}
        minHeight={0}
        overflowY="auto"
      >
        <AnalyticsArea name="inbox.preview" overrideParent>
          <Outlet />
        </AnalyticsArea>
      </Stack>
    </Stack>
  );

  if (!isSplitView) {
    return (
      <Stack flex={1} minWidth={0} minHeight={0}>
        {list}
        {preview}
      </Stack>
    );
  }

  return (
    <SplitPanel
      defaultSize={INBOX_LIST_DEFAULT_SIZE}
      initialSize={storedSize}
      minSize={INBOX_LIST_MIN_SIZE}
      maxSize={INBOX_LIST_MAX_SIZE}
      onResizeEnd={({endSize}) => setStoredSize(endSize)}
      sized={list}
      fill={preview}
    />
  );
}

export default function Inbox() {
  const organization = useOrganization();

  if (!organization.features.includes('universal-inbox')) {
    return <NotFound />;
  }

  return (
    <SentryDocumentTitle title={t('Inbox')} orgSlug={organization.slug}>
      <TopBar.Slot
        name="breadcrumbs"
        title={{
          type: 'page-title',
          label: t('Inbox'),
          trailingActions: {type: 'badge', element: <FeatureBadge type="alpha" />},
        }}
      />
      <Stack flex={1} minHeight={0} overflow="hidden" contain="size">
        <InboxContent />
      </Stack>
    </SentryDocumentTitle>
  );
}
