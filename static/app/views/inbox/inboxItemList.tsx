import {useId, type ReactNode} from 'react';
import styled from '@emotion/styled';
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
import {Text} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';

import {InteractionStateLayer} from 'sentry/components/interactionStateLayer';
import {Placeholder} from 'sentry/components/placeholder';
import {TimeSince} from 'sentry/components/timeSince';
import {UnreadIndicator} from 'sentry/components/unreadIndicator';
import {t} from 'sentry/locale';
import {useListItemCheckboxContext} from 'sentry/utils/list/useListItemCheckboxState';
import * as qs from 'sentry/utils/url/qs';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useProjectFromId} from 'sentry/utils/useProjectFromId';

import {
  removeInboxItemsMutationOptions,
  updateInboxItemsMutationOptions,
} from './inboxApiOptions';
import type {InboxFilters, InboxIssueMetadata, InboxItem} from './types';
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
  return (
    <Stack as="ul" aria-busy={isLoading} padding="0" margin="0">
      {items.map(item => (
        <InboxItemListItem
          key={item.id}
          item={item}
          filters={filters}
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
  filters: InboxFilters;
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
  filters,
  children,
}: InboxItemRowProps & {children: ReactNode}) {
  const organization = useOrganization();
  const checkboxState = useListItemCheckboxContext();
  const checkboxId = useId();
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
    <Container position="relative" padding="xl" borderBottomColor="primary">
      {props => (
        <ItemRow {...props} data-inbox-item data-selected={isSelected}>
          <InteractionStateLayer />
          <Grid columns="max-content 8px minmax(0, 1fr)" gap="xs md" align="center">
            <Container
              column="1 / 2"
              row="1 / span 2"
              alignSelf="stretch"
              position="relative"
            >
              {hitAreaProps => <CheckboxHitArea {...hitAreaProps} htmlFor={checkboxId} />}
            </Container>
            <Flex column="1" row="1">
              <ItemCheckbox
                id={checkboxId}
                aria-label={t('Select %s', title)}
                checked={checkboxState.isSelected(item.id) !== false}
                disabled={checkboxState.isSelected(item.id) === 'all-selected'}
                onChange={() => checkboxState.toggleSelected(item.id)}
              />
            </Flex>
            <Flex column="2" row="1">
              {item.isUnread && (
                <UnreadIndicator data-test-id="unread-inbox-item-indicator" />
              )}
            </Flex>
            <Flex column="3" row="1" gap="md" align="center" justify="between">
              <Flex gap="sm" align="center" minWidth={0}>
                {linkProps => (
                  <ItemLink
                    {...linkProps}
                    to={{
                      pathname: itemPath,
                      query: {...filters, ...qs.parse(search)},
                      hash,
                    }}
                    aria-current={isSelected ? 'true' : undefined}
                  >
                    <SubjectIcon size="sm" />
                    <Text bold ellipsis>
                      {title}
                    </Text>
                  </ItemLink>
                )}
              </Flex>
              <Grid
                columns="max-content"
                align="center"
                justifyItems="end"
                flexShrink={0}
              >
                <Container column="1" row="1">
                  <Text data-inbox-item-timestamp size="sm" variant="muted" wrap="nowrap">
                    <TimeSince
                      date={item.lastActivityAt}
                      unitStyle="narrow"
                      suffix=""
                      disabledAbsoluteTooltip
                    />
                  </Text>
                </Container>
                <Flex column="1" row="1" height="0" align="center">
                  {actionProps => (
                    <ItemActions {...actionProps}>
                      <DropdownMenu
                        size="sm"
                        position="bottom-end"
                        strategy="fixed"
                        isDisabled={isUpdating || isRemoving}
                        trigger={triggerProps => (
                          <OverlayTrigger.IconButton
                            {...triggerProps}
                            aria-label={t('Actions for %s', title)}
                            icon={<IconEllipsis />}
                            size="xs"
                            variant="transparent"
                          />
                        )}
                        items={[
                          {
                            key: 'read-state',
                            label: item.isUnread
                              ? t('Mark as read')
                              : t('Mark as unread'),
                            leadingItems: item.isUnread ? (
                              <IconCheckmark />
                            ) : (
                              <IconMail />
                            ),
                            onAction: () =>
                              updateInboxItems(
                                {selection: [item.id], update: {isRead: item.isUnread}},
                                {
                                  onError: () =>
                                    toast.error(t('Unable to update read status')),
                                }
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
                    </ItemActions>
                  )}
                </Flex>
              </Grid>
            </Flex>
            <Stack column="3" row="2" gap="xs" minWidth={0}>
              {children}
            </Stack>
          </Grid>
        </ItemRow>
      )}
    </Container>
  );
}

const ItemRow = styled('li')`
  list-style: none;

  &:hover,
  &:has([aria-haspopup]:focus-visible),
  &:has([aria-expanded='true']) {
    [data-inbox-item-timestamp] {
      opacity: 0;
    }
  }

  @media (hover: none) {
    [data-inbox-item-timestamp] {
      opacity: 0;
    }
  }

  &[data-selected='true'] {
    background: ${p =>
      p.theme.tokens.interactive.transparent.accent.selected.background.rest};
  }
`;

const ItemActions = styled('div')`
  z-index: 1;
  opacity: 0;
  pointer-events: none;

  [data-inbox-item]:hover &,
  &:has(:focus-visible),
  &:has([aria-expanded='true']) {
    opacity: 1;
    pointer-events: auto;
  }

  @media (hover: none) {
    opacity: 1;
    pointer-events: auto;
  }
`;

// Applies a larger hitbox area for the checkbox so it's easier to click.
// Should cover the entire left side of the list item.
const CheckboxHitArea = styled('label')`
  z-index: 1;
  max-width: none;
  margin-top: -${p => p.theme.space.xl};
  margin-right: -${p => p.theme.space.md};
  margin-bottom: -${p => p.theme.space.xl};
  margin-left: -${p => p.theme.space.xl};
  cursor: pointer;
`;

// Sits above the hit area so the checkbox keeps its own hover state
const ItemCheckbox = styled(Checkbox)`
  z-index: 1;
`;

// The link stretches over the whole row so that the entire row stays clickable
const ItemLink = styled(Link)`
  color: ${p => p.theme.tokens.content.primary};

  &:hover {
    color: ${p => p.theme.tokens.content.primary};
  }

  &::after {
    content: '';
    position: absolute;
    inset: 0;
  }

  &:focus-visible {
    box-shadow: none;
  }

  &:focus-visible::after {
    ${p => p.theme.focusRing()};
  }
`;
