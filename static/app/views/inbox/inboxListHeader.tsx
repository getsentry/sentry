import {useTheme} from '@emotion/react';
import {IconCheckmark} from '@sentry/icons/checkmark';
import {IconClock} from '@sentry/icons/clock';
import {IconEllipsis} from '@sentry/icons/ellipsis';
import {IconSettings} from '@sentry/icons/settings';

import {Button} from '@sentry/scraps/button';
import {Checkbox} from '@sentry/scraps/checkbox';
import {openConfirmModal} from '@sentry/scraps/confirm';
import {DropdownMenu} from '@sentry/scraps/dropdownMenu';
import {Container, Flex} from '@sentry/scraps/layout';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {Text} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';

import {t, tn} from 'sentry/locale';
import {useListItemCheckboxContext} from 'sentry/utils/list/useListItemCheckboxState';

import {InboxFilterMenu} from './inboxFilters';
import type {InboxFilters, SetInboxFilters} from './useInboxFilters';
import {useInboxItemActions} from './useInboxItemActions';

interface InboxListHeaderProps {
  filters: InboxFilters;
  setFilters: SetInboxFilters;
}

export function InboxListHeader({filters, setFilters}: InboxListHeaderProps) {
  const theme = useTheme();
  const {deselectAll, isSelected, knownIds, selectAll} = useListItemCheckboxContext();
  // A refetch can remove checked rows without resetting the selection.
  const selectedIds = knownIds.filter(isSelected);
  const hasSelection = selectedIds.length > 0;
  const allSelected = hasSelection && selectedIds.length === knownIds.length;
  const {setArchived, updateInboxItems, updateInboxItemsAsync} = useInboxItemActions();

  const confirmMarkAllRead = () =>
    openConfirmModal({
      message: filters.archived
        ? t('Mark all archived items as read, including items hidden by filters?')
        : t('Mark all items in your inbox as read, including items hidden by filters?'),
      confirmText: t('Mark all as read'),
      onConfirm: async () => {
        await updateInboxItemsAsync({
          target: 'all',
          archived: filters.archived,
          isRead: true,
        });
      },
      errorMessage: t('Unable to mark all items as read.'),
    });

  const confirmArchiveAllRead = () =>
    openConfirmModal({
      message: t(
        'Archive all read items in your inbox, including items hidden by filters?'
      ),
      confirmText: t('Archive all read'),
      onConfirm: async () => {
        const {updatedCount} = await updateInboxItemsAsync({
          target: 'all-read',
          isArchived: true,
        });
        toast.success(tn('Archived %s item', 'Archived %s items', updatedCount));
      },
      errorMessage: t('Unable to archive read items.'),
    });

  const handleMarkRead = () => {
    updateInboxItems({target: selectedIds, archived: filters.archived, isRead: true});
    deselectAll();
  };

  const handleArchive = () => {
    void setArchived(selectedIds, !filters.archived);
    deselectAll();
  };

  return (
    <Container padding="md xl" borderBottomColor="primary" flexShrink={0}>
      <Flex align="center" justify="between" gap="md" minHeight={theme.form.sm.height}>
        <Flex align="center" gap="2xl" minWidth={0}>
          <Checkbox
            aria-label={t('Select all')}
            checked={hasSelection && !allSelected ? 'indeterminate' : allSelected}
            disabled={knownIds.length === 0}
            onChange={allSelected ? deselectAll : selectAll}
          />
          {filters.archived && !hasSelection && (
            <Text size="sm" variant="muted">
              {t('Archived')}
            </Text>
          )}
          {hasSelection && (
            <Text size="sm" variant="muted" wrap="nowrap">
              {t('%s selected', selectedIds.length)}
            </Text>
          )}
        </Flex>
        {hasSelection ? (
          <Flex align="center" gap="md">
            <Button size="xs" onClick={handleMarkRead}>
              {t('Mark as read')}
            </Button>
            <Button size="xs" onClick={handleArchive}>
              {filters.archived ? t('Restore') : t('Archive')}
            </Button>
          </Flex>
        ) : (
          <Flex align="center" gap="xs">
            <InboxFilterMenu filters={filters} setFilters={setFilters} />
            <DropdownMenu
              size="sm"
              position="bottom-end"
              trigger={triggerProps => (
                <OverlayTrigger.IconButton
                  {...triggerProps}
                  size="sm"
                  variant="transparent"
                  icon={<IconEllipsis />}
                  aria-label={t('Inbox actions')}
                />
              )}
              items={[
                {
                  key: 'inbox-actions',
                  children: [
                    {
                      key: 'mark-all-read',
                      label: t('Mark all as read'),
                      leadingItems: <IconCheckmark />,
                      onAction: confirmMarkAllRead,
                    },
                    {
                      key: 'archive-all-read',
                      label: t('Archive all read'),
                      leadingItems: <IconClock />,
                      onAction: confirmArchiveAllRead,
                      hidden: filters.archived,
                    },
                  ],
                },
                {
                  key: 'notification-settings',
                  label: t('Notification settings'),
                  leadingItems: <IconSettings />,
                  to: '/settings/account/notifications/inbox/',
                },
              ]}
            />
          </Flex>
        )}
      </Flex>
    </Container>
  );
}
