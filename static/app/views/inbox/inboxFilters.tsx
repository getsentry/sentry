import {IconChat} from '@sentry/icons/chat';
import {IconCircleCheckmark} from '@sentry/icons/circleCheckmark';
import {IconClock} from '@sentry/icons/clock';
import {IconFilter} from '@sentry/icons/filter';
import {IconGroup} from '@sentry/icons/group';
import {IconList} from '@sentry/icons/list';
import {IconMail} from '@sentry/icons/mail';
import {IconPullRequest} from '@sentry/icons/pullRequest';
import {IconUser} from '@sentry/icons/user';

import {CompositeSelect, type SelectOption} from '@sentry/scraps/compactSelect';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';

import {t} from 'sentry/locale';

import {INBOX_EVENT_TYPES, INBOX_SUBJECT_TYPES, type InboxEventType} from './types';
import type {InboxFilters, SetInboxFilters} from './useInboxFilters';
import {INBOX_EVENT_GROUP, INBOX_SUBJECT_CONFIG} from './utils';

const INBOX_OPTIONS_BY_RECIPIENT = {
  user: {value: 'user', label: t('Me'), leadingItems: <IconUser size="xs" />},
  team: {value: 'team', label: t('My teams'), leadingItems: <IconGroup size="xs" />},
  all: {value: 'all', label: t('Me & my teams'), leadingItems: <IconList size="xs" />},
} satisfies {[Recipient in InboxFilters['recipient']]: SelectOption<Recipient>};
const INBOX_OPTIONS = Object.values(INBOX_OPTIONS_BY_RECIPIENT);

const SHOW_OPTIONS = [
  {value: 'all', label: t('All items'), leadingItems: <IconList size="xs" />},
  {value: 'unread', label: t('Unread'), leadingItems: <IconMail size="xs" />},
  {value: 'archived', label: t('Archived'), leadingItems: <IconClock size="xs" />},
] satisfies Array<SelectOption<InboxFilters['status'] | 'archived'>>;

const TYPE_OPTIONS = [
  {
    value: 'assignedOrAdded',
    label: t('Assigned or added'),
    leadingItems: <IconUser size="xs" />,
  },
  {value: 'mentioned', label: t('Mentioned'), leadingItems: <IconChat size="xs" />},
  {
    value: 'completed',
    label: t('Completed'),
    leadingItems: <IconCircleCheckmark size="xs" />,
  },
  {value: 'prReady', label: t('PR ready'), leadingItems: <IconPullRequest size="xs" />},
] satisfies Array<SelectOption<(typeof INBOX_EVENT_GROUP)[InboxEventType]>>;

const SUBJECT_OPTIONS = INBOX_SUBJECT_TYPES.map(value => {
  const {label, icon: Icon} = INBOX_SUBJECT_CONFIG[value];
  return {value, label, leadingItems: <Icon size="xs" />};
});

interface InboxFilterControlProps {
  filters: InboxFilters;
  setFilters: SetInboxFilters;
}

export function InboxFilterMenu({filters, setFilters}: InboxFilterControlProps) {
  const inbox = INBOX_OPTIONS_BY_RECIPIENT[filters.recipient];
  const selectedGroups = new Set(filters.eventType.map(type => INBOX_EVENT_GROUP[type]));

  return (
    <CompositeSelect
      size="sm"
      menuWidth={240}
      maxMenuHeight={540}
      position="bottom-end"
      trigger={props => (
        <OverlayTrigger.IconButton
          {...props}
          variant="transparent"
          icon={<IconFilter />}
          aria-label={
            filters.archived
              ? t('Filters, Archived, %s', inbox.label)
              : t('Filters, %s', inbox.label)
          }
        />
      )}
    >
      <CompositeSelect.Region
        label={t('Recipient')}
        options={INBOX_OPTIONS}
        value={filters.recipient}
        closeOnSelect={false}
        onChange={({value}) => setFilters({recipient: value})}
      />
      <CompositeSelect.Region
        label={t('Show')}
        options={SHOW_OPTIONS}
        value={filters.archived ? 'archived' : filters.status}
        closeOnSelect={false}
        onChange={({value}) =>
          setFilters(
            value === 'archived'
              ? {archived: true, status: 'all'}
              : {archived: false, status: value}
          )
        }
      />
      <CompositeSelect.Region
        label={t('Subject')}
        multiple
        options={SUBJECT_OPTIONS}
        value={filters.subjectType}
        onChange={options =>
          setFilters({subjectType: options.map(option => option.value)})
        }
      />
      <CompositeSelect.Region
        label={t('Type')}
        multiple
        options={TYPE_OPTIONS}
        value={[...selectedGroups]}
        onChange={options => {
          const groups = new Set(options.map(option => option.value));
          setFilters({
            eventType: INBOX_EVENT_TYPES.filter(type => {
              const group = INBOX_EVENT_GROUP[type];
              // Keep exact event types from shared links when another group changes.
              return (
                groups.has(group) &&
                (!selectedGroups.has(group) || filters.eventType.includes(type))
              );
            }),
          });
        }}
      />
    </CompositeSelect>
  );
}
