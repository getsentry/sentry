import type {ComponentType} from 'react';
import {IconFile} from '@sentry/icons/file';
import {IconFilter} from '@sentry/icons/filter';
import {IconSubscribed} from '@sentry/icons/subscribed';
import type {SVGIconProps} from '@sentry/icons/svgIcon';
import {IconUser} from '@sentry/icons/user';

import {Chip} from '@sentry/scraps/chip';
import {DropdownMenu, type MenuItemProps} from '@sentry/scraps/dropdownMenu';
import {InfoText} from '@sentry/scraps/info';
import {Flex} from '@sentry/scraps/layout';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';

import {t} from 'sentry/locale';

import {
  INBOX_EVENT_TYPES,
  INBOX_RECIPIENTS,
  INBOX_SUBJECT_TYPES,
  type InboxFilters,
} from './types';
import type {SetInboxFilters} from './useInboxFilters';
import {
  hasInboxFilters,
  INBOX_EVENT_GROUP_LABELS,
  INBOX_EVENT_TYPE_CONFIG,
  INBOX_RECIPIENT_LABELS,
  INBOX_SUBJECT_CONFIG,
} from './utils';

interface InboxFilterCategory {
  icon: ComponentType<SVGIconProps>;
  key: keyof InboxFilters;
  label: string;
}

const SUBJECT_TYPE_CATEGORY: InboxFilterCategory = {
  key: 'subjectType',
  label: t('Subject'),
  icon: IconFile,
};

const EVENT_TYPE_CATEGORY: InboxFilterCategory = {
  key: 'eventType',
  label: t('Type'),
  icon: IconSubscribed,
};

const EVENT_TYPE_OPTIONS = Object.entries(INBOX_EVENT_GROUP_LABELS).map(
  ([group, label]) => ({
    key: `eventType:${group}`,
    label,
    eventTypes: INBOX_EVENT_TYPES.filter(
      type => INBOX_EVENT_TYPE_CONFIG[type].filterGroup === group
    ),
  })
);

const RECIPIENT_CATEGORY: InboxFilterCategory = {
  key: 'recipient',
  label: t('Recipient'),
  icon: IconUser,
};

function toggleValues<T>(selected: T[], ...values: T[]): T[] {
  return values.some(value => selected.includes(value))
    ? selected.filter(value => !values.includes(value))
    : [...selected, ...values];
}

function getFilterMenuItems(
  filters: InboxFilters,
  setFilters: SetInboxFilters
): MenuItemProps[] {
  const SubjectTypeIcon = SUBJECT_TYPE_CATEGORY.icon;
  const EventTypeIcon = EVENT_TYPE_CATEGORY.icon;
  const RecipientIcon = RECIPIENT_CATEGORY.icon;

  return [
    {
      key: RECIPIENT_CATEGORY.key,
      label: RECIPIENT_CATEGORY.label,
      leadingItems: <RecipientIcon />,
      submenu: true,
      children: INBOX_RECIPIENTS.map(recipient => ({
        key: `recipient:${recipient}`,
        label: INBOX_RECIPIENT_LABELS[recipient],
        isSelected: filters.recipient.includes(recipient),
        closeOnSelect: false,
        onAction: () =>
          setFilters(prev => ({recipient: toggleValues(prev.recipient, recipient)})),
      })),
    },
    {
      key: SUBJECT_TYPE_CATEGORY.key,
      label: SUBJECT_TYPE_CATEGORY.label,
      leadingItems: <SubjectTypeIcon />,
      submenu: {search: {placeholder: t('Filter\u2026')}},
      children: INBOX_SUBJECT_TYPES.map(subjectType => ({
        key: `subjectType:${subjectType}`,
        label: INBOX_SUBJECT_CONFIG[subjectType].label,
        isSelected: filters.subjectType.includes(subjectType),
        closeOnSelect: false,
        onAction: () =>
          setFilters(prev => ({
            subjectType: toggleValues(prev.subjectType, subjectType),
          })),
      })),
    },
    {
      key: EVENT_TYPE_CATEGORY.key,
      label: EVENT_TYPE_CATEGORY.label,
      leadingItems: <EventTypeIcon />,
      submenu: {search: {placeholder: t('Filter\u2026')}},
      children: EVENT_TYPE_OPTIONS.map(({key, label, eventTypes}) => ({
        key,
        label,
        isSelected: eventTypes.some(type => filters.eventType.includes(type)),
        closeOnSelect: false,
        onAction: () =>
          setFilters(prev => ({eventType: toggleValues(prev.eventType, ...eventTypes)})),
      })),
    },
  ];
}

interface InboxFilterControlProps {
  filters: InboxFilters;
  setFilters: SetInboxFilters;
}

export function InboxFilterMenu({filters, setFilters}: InboxFilterControlProps) {
  return (
    <DropdownMenu
      size="sm"
      items={getFilterMenuItems(filters, setFilters)}
      position="bottom-end"
      trigger={triggerProps => (
        <OverlayTrigger.IconButton
          {...triggerProps}
          size="sm"
          icon={<IconFilter />}
          variant="transparent"
          aria-label={t('Filter')}
        />
      )}
    />
  );
}

export function InboxFilterPills({filters, setFilters}: InboxFilterControlProps) {
  if (!hasInboxFilters(filters)) {
    return null;
  }

  return (
    <Flex wrap="wrap" align="center" gap="sm">
      {filters.recipient.length > 0 && (
        <InboxFilterPill
          category={RECIPIENT_CATEGORY}
          valueLabels={filters.recipient.map(
            recipient => INBOX_RECIPIENT_LABELS[recipient]
          )}
          onRemove={() => setFilters({recipient: null})}
        />
      )}
      {filters.subjectType.length > 0 && (
        <InboxFilterPill
          category={SUBJECT_TYPE_CATEGORY}
          valueLabels={filters.subjectType.map(
            subjectType => INBOX_SUBJECT_CONFIG[subjectType].label
          )}
          onRemove={() => setFilters({subjectType: null})}
        />
      )}
      {filters.eventType.length > 0 && (
        <InboxFilterPill
          category={EVENT_TYPE_CATEGORY}
          valueLabels={Array.from(
            new Set(
              filters.eventType.map(type => INBOX_EVENT_TYPE_CONFIG[type].filterGroup)
            ),
            group => INBOX_EVENT_GROUP_LABELS[group]
          )}
          onRemove={() => setFilters({eventType: null})}
        />
      )}
    </Flex>
  );
}

interface InboxFilterPillProps {
  category: InboxFilterCategory;
  onRemove: () => void;
  valueLabels: string[];
}

function InboxFilterPill({category, valueLabels, onRemove}: InboxFilterPillProps) {
  const CategoryIcon = category.icon;
  const [firstLabel, ...otherLabels] = valueLabels;

  return (
    <Chip.Root size="sm">
      <Flex align="center">
        <CategoryIcon size="xs" variant="muted" />
      </Flex>
      <Chip.Property>{category.label}</Chip.Property>
      <Chip.Operator>{t('is')}</Chip.Operator>
      <Chip.Value>
        {otherLabels.length > 0 ? (
          <InfoText title={valueLabels.join(', ')} variant="inherit">
            {t('%s +%s', firstLabel, otherLabels.length)}
          </InfoText>
        ) : (
          firstLabel
        )}
      </Chip.Value>
      <Chip.Dismiss
        aria-label={t('Remove %s filter', category.label)}
        onClick={onRemove}
      />
    </Chip.Root>
  );
}
