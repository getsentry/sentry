import {useId, type ReactNode} from 'react';
import {IconCheckmark} from '@sentry/icons/checkmark';
import {IconDelete} from '@sentry/icons/delete';
import {IconEllipsis} from '@sentry/icons/ellipsis';
import {IconMail} from '@sentry/icons/mail';
import {useMutation, useQueryClient} from '@tanstack/react-query';

import {ProjectAvatar} from '@sentry/scraps/avatar';
import {Checkbox} from '@sentry/scraps/checkbox';
import {DropdownMenu} from '@sentry/scraps/dropdownMenu';
import {Container, Flex, Grid, Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {RevealOnHover} from '@sentry/scraps/revealOnHover';
import {StatusIndicator} from '@sentry/scraps/statusIndicator';
import {Text} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';
import {Tooltip} from '@sentry/scraps/tooltip';

import {InteractionStateLayer} from 'sentry/components/interactionStateLayer';
import {Placeholder} from 'sentry/components/placeholder';
import {TimeSince} from 'sentry/components/timeSince';
import {t} from 'sentry/locale';
import {useListItemCheckboxContext} from 'sentry/utils/list/useListItemCheckboxState';
import * as qs from 'sentry/utils/url/qs';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useProjectFromId} from 'sentry/utils/useProjectFromId';

import {
  removeInboxItemsMutationOptions,
  updateInboxItemsMutationOptions,
} from './inboxApiOptions';
import type {InboxIssueMetadata, InboxItem} from './types';
import {useInboxFilterSearch, type InboxFilters} from './useInboxFilters';
import {INBOX_SUBJECT_CONFIG} from './utils';

interface InboxItemListProps {
  filters: InboxFilters;
  isLoading: boolean;
  items: InboxItem[];
  selectedItemId: string | null;
}

export function InboxItemList({
  items,
  selectedItemId,
  filters,
  isLoading,
}: InboxItemListProps) {
  const filterQuery = qs.parse(useInboxFilterSearch(filters));
  return (
    <Stack as="ul" aria-busy={isLoading} padding="0" margin="0">
      {items.map(item => (
        <InboxItemListItem
          key={item.id}
          item={item}
          filterQuery={filterQuery}
          isSelected={item.id === selectedItemId}
        />
      ))}
      {isLoading &&
        Array.from({length: 3}, (_, index) => (
          <Grid
            as="li"
            key={index}
            aria-hidden="true"
            columns="16px minmax(0, 1fr) 24px"
            align="center"
            gap="sm xl"
            padding="xl"
            borderBottomColor="primary"
          >
            <Placeholder width="16px" height="16px" />
            <Placeholder width="75%" height="16px" />
            <Placeholder height="12px" />
            <Container column="2">
              <Placeholder width="50%" height="12px" />
            </Container>
          </Grid>
        ))}
    </Stack>
  );
}

interface InboxItemRowProps {
  filterQuery: qs.ParsedQuery;
  isSelected: boolean;
  item: InboxItem;
}

function InboxItemListItem(props: InboxItemRowProps) {
  const {subject} = props.item;
  switch (subject.type) {
    case 'issue':
      return <InboxIssueItem {...props} metadata={subject.metadata} />;
    default:
      return <DefaultInboxItem {...props} />;
  }
}

function InboxIssueItem({
  metadata,
  ...props
}: InboxItemRowProps & {metadata: InboxIssueMetadata}) {
  const project = useProjectFromId({project_id: metadata.project.id});

  return (
    <InboxItemRow {...props}>
      <Flex align="center" gap="2xs" minWidth={0}>
        <ProjectAvatar project={project ?? metadata.project} size={12} />
        <Text size="sm" variant="muted" ellipsis>
          {metadata.shortId}
        </Text>
      </Flex>
      <InboxItemSummary summary={props.item.latestEvent.summary} />
    </InboxItemRow>
  );
}

function DefaultInboxItem(props: InboxItemRowProps) {
  return (
    <InboxItemRow {...props}>
      <InboxItemSummary summary={props.item.latestEvent.summary} />
    </InboxItemRow>
  );
}

function InboxItemSummary({summary}: {summary: string}) {
  return (
    <Text size="sm" ellipsis>
      {summary}
    </Text>
  );
}

function InboxItemRow({
  item,
  isSelected,
  filterQuery,
  children,
}: InboxItemRowProps & {children: ReactNode}) {
  const organization = useOrganization();
  const checkboxState = useListItemCheckboxContext();
  const titleId = useId();
  const {type, title} = item.subject;
  const SubjectIcon = INBOX_SUBJECT_CONFIG[type].icon;
  const {pathname, search, hash} = new URL(item.url);
  // Link expects an org-scoped path and strips the prefix on customer domains.
  const itemPath = pathname.startsWith('/organizations/')
    ? pathname
    : `/organizations/${organization.slug}${pathname}`;
  const queryClient = useQueryClient();
  const {mutate: updateInboxItems, isPending: isUpdating} = useMutation(
    updateInboxItemsMutationOptions({organization, queryClient})
  );
  const {mutate: removeInboxItems, isPending: isRemoving} = useMutation({
    ...removeInboxItemsMutationOptions({organization, queryClient}),
    onSuccess: () =>
      toast.success(t('Removed 1 item'), {
        action: {
          label: t('Undo'),
          onClick: () =>
            updateInboxItems({selection: [item.id], update: {undoRemoval: true}}),
        },
      }),
    onError: () => toast.error(t('Unable to remove item')),
  });

  return (
    <RevealOnHover>
      {rowProps => (
        <Grid
          {...rowProps}
          as="li"
          position="relative"
          columns="max-content 12px minmax(0, 1fr) 32px"
          rows="auto auto"
          gap="xs 0"
          borderBottomColor="primary"
          background={isSelected ? 'transparent.accent.muted' : undefined}
        >
          <InteractionStateLayer />
          <Grid
            as="label"
            column="1"
            row="1 / span 2"
            rows="subgrid"
            align="center"
            padding="xl md xl xl"
            cursor="pointer"
          >
            <Checkbox
              aria-label={t('Select %s', title)}
              checked={checkboxState.isSelected(item.id) !== false}
              disabled={checkboxState.isSelected(item.id) === 'all-selected'}
              onChange={({nativeEvent}) =>
                checkboxState.toggleSelected(
                  item.id,
                  (nativeEvent as MouseEvent).shiftKey
                )
              }
            />
          </Grid>
          <Grid
            column="2 / -1"
            row="1 / span 2"
            columns="subgrid"
            rows="subgrid"
            align="center"
            padding="xl 0"
          >
            {linkProps => (
              <Link
                {...linkProps}
                to={{
                  pathname: itemPath,
                  query: {...filterQuery, ...qs.parse(search)},
                  hash,
                }}
                aria-labelledby={titleId}
                aria-current={isSelected ? 'true' : undefined}
              >
                {item.isUnread && (
                  <Flex column="1" row="1">
                    <Tooltip title={t('Unread')} skipWrapper>
                      <StatusIndicator
                        variant="accent"
                        animationIterationCount={0}
                        aria-label={t('Unread')}
                        data-test-id="unread-inbox-item-indicator"
                      />
                    </Tooltip>
                  </Flex>
                )}
                <Flex column="2" row="1" gap="sm" align="center" minWidth={0}>
                  <SubjectIcon size="sm" variant="primary" />
                  <Text id={titleId} bold ellipsis>
                    {title}
                  </Text>
                  <Text size="sm" variant="muted" wrap="nowrap">
                    <TimeSince
                      date={item.lastActivityAt}
                      unitStyle="narrow"
                      suffix=""
                      disabledAbsoluteTooltip
                    />
                  </Text>
                </Flex>
                <Stack column="2 / -1" row="2" gap="xs" minWidth={0} padding="0 xl 0 0">
                  {children}
                </Stack>
              </Link>
            )}
          </Grid>
          <Flex
            column="4"
            row="1"
            align="center"
            padding="xl xl 0 0"
            pointerEvents="none"
          >
            <Flex height={0} align="center" pointerEvents="auto">
              <DropdownMenu
                size="sm"
                position="bottom-end"
                strategy="fixed"
                isDisabled={isUpdating || isRemoving}
                trigger={(triggerProps, isOpen) => (
                  <RevealOnHover.Action visible={isOpen}>
                    <OverlayTrigger.IconButton
                      {...triggerProps}
                      aria-label={t('Actions for %s', title)}
                      icon={<IconEllipsis />}
                      size="xs"
                      variant="transparent"
                    />
                  </RevealOnHover.Action>
                )}
                items={[
                  {
                    key: 'read-state',
                    label: item.isUnread ? t('Mark as read') : t('Mark as unread'),
                    leadingItems: item.isUnread ? <IconCheckmark /> : <IconMail />,
                    onAction: () =>
                      updateInboxItems(
                        {selection: [item.id], update: {isRead: item.isUnread}},
                        {onError: () => toast.error(t('Unable to update read status'))}
                      ),
                  },
                  {
                    key: 'remove',
                    label: t('Remove'),
                    leadingItems: <IconDelete />,
                    onAction: () => {
                      if (checkboxState.isSelected(item.id)) {
                        checkboxState.toggleSelected(item.id);
                      }
                      removeInboxItems({ids: [item.id]});
                    },
                  },
                ]}
              />
            </Flex>
          </Flex>
        </Grid>
      )}
    </RevealOnHover>
  );
}
