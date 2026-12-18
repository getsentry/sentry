import {IconFile} from '@sentry/icons/file';
import {IconFilter} from '@sentry/icons/filter';
import {IconSubscribed} from '@sentry/icons/subscribed';
import {IconUser} from '@sentry/icons/user';

import {DropdownMenu, type MenuItemProps} from '@sentry/scraps/dropdownMenu';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';

import {t} from 'sentry/locale';

import {
  INBOX_EVENT_TYPES,
  INBOX_RECIPIENTS,
  INBOX_SUBJECT_TYPES,
  type InboxEventType,
} from './types';
import type {InboxFilters, SetInboxFilters} from './useInboxFilters';
import {INBOX_EVENT_GROUP, INBOX_SUBJECT_CONFIG} from './utils';

const RECIPIENT_LABELS = {user: t('Me'), team: t('My teams')};

const SHOW_OPTIONS = [
  {key: 'all', label: t('Inbox')},
  {key: 'unread', label: t('Unread')},
  {key: 'archived', label: t('Archived')},
] as const;

const TYPE_OPTIONS = [
  {key: 'assignedOrAdded', label: t('Assigned or added')},
  {key: 'mentioned', label: t('Mentioned')},
  {key: 'completed', label: t('Completed')},
  {key: 'prReady', label: t('PR ready')},
] satisfies Array<{key: (typeof INBOX_EVENT_GROUP)[InboxEventType]; label: string}>;

function toggleSelection<T extends string>(
  choices: readonly T[],
  selected: T[],
  ...values: T[]
) {
  const remove = values.some(value => selected.includes(value));
  // Keep the canonical order so reselecting all options clears the URL parameter.
  return choices.filter(value =>
    values.includes(value) ? !remove : selected.includes(value)
  );
}

interface InboxFilterControlProps {
  filters: InboxFilters;
  setFilters: SetInboxFilters;
}

export function getInboxFilterMenuItems({
  filters,
  setFilters,
}: InboxFilterControlProps): MenuItemProps[] {
  const show = filters.archived ? 'archived' : filters.status;

  return [
    {
      key: 'show',
      children: SHOW_OPTIONS.map(option => ({
        ...option,
        isSelected: show === option.key,
        onAction: () =>
          setFilters(
            option.key === 'archived'
              ? {archived: true, status: 'all'}
              : {archived: false, status: option.key}
          ),
      })),
    },
    {
      key: 'recipient',
      label: t('Recipient'),
      leadingItems: <IconUser />,
      submenu: {selectionMode: 'multiple'},
      children: INBOX_RECIPIENTS.map(key => ({
        key,
        label: RECIPIENT_LABELS[key],
        isSelected: filters.recipient.includes(key),
        onAction: () =>
          setFilters(prev => ({
            recipient: toggleSelection(INBOX_RECIPIENTS, prev.recipient, key),
          })),
      })),
    },
    {
      key: 'subject',
      label: t('Subject'),
      leadingItems: <IconFile />,
      submenu: {selectionMode: 'multiple'},
      children: INBOX_SUBJECT_TYPES.map(key => ({
        key,
        label: INBOX_SUBJECT_CONFIG[key].label,
        isSelected: filters.subjectType.includes(key),
        onAction: () =>
          setFilters(prev => ({
            subjectType: toggleSelection(INBOX_SUBJECT_TYPES, prev.subjectType, key),
          })),
      })),
    },
    {
      key: 'type',
      label: t('Notification type'),
      leadingItems: <IconSubscribed />,
      submenu: {selectionMode: 'multiple'},
      children: TYPE_OPTIONS.map(option => {
        const types = INBOX_EVENT_TYPES.filter(
          type => INBOX_EVENT_GROUP[type] === option.key
        );
        return {
          ...option,
          isSelected: types.some(type => filters.eventType.includes(type)),
          onAction: () =>
            setFilters(prev => ({
              eventType: toggleSelection(INBOX_EVENT_TYPES, prev.eventType, ...types),
            })),
        };
      }),
    },
  ];
}

export function InboxFilterMenu({filters, setFilters}: InboxFilterControlProps) {
  const [recipient] = filters.recipient;
  const recipientLabel =
    filters.recipient.length === INBOX_RECIPIENTS.length
      ? t('Me & my teams')
      : recipient
        ? RECIPIENT_LABELS[recipient]
        : t('No recipients');

  return (
    <DropdownMenu
      size="sm"
      minMenuWidth={200}
      position="bottom-end"
      closeOnSelect={false}
      trigger={props => (
        <OverlayTrigger.IconButton
          {...props}
          variant="transparent"
          icon={<IconFilter />}
          aria-label={
            filters.archived
              ? t('Filters, Archived, %s', recipientLabel)
              : t('Filters, %s', recipientLabel)
          }
        />
      )}
      items={getInboxFilterMenuItems({filters, setFilters})}
    />
  );
}
