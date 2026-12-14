import type {LocationDescriptor} from 'history';

import {Table, type TableColumnConfig} from '@sentry/scraps/table';

import {t} from 'sentry/locale';

export type TagSort = 'date' | 'count';

const COLUMNS: TableColumnConfig[] = [
  {key: 'value', width: '1fr'},
  {key: 'lastSeen', width: 'min-content', visible: {xs: true}},
  {key: 'count', width: 'min-content'},
  {key: 'share', width: 'min-content', visible: {sm: true}},
  {key: 'actions', width: 'min-content'},
];

export function TagDetailsTable({
  children,
  sort,
  getSortLocation,
}: {
  children: React.ReactNode;
  getSortLocation: (sort: TagSort) => LocationDescriptor;
  sort: TagSort;
}) {
  return (
    <Table
      aria-label={t('Tag values')}
      columns={COLUMNS}
      density="compressed"
      header={
        <Table.HeaderRow>
          <Table.HeaderCell>{t('Value')}</Table.HeaderCell>
          <Table.HeaderCell
            sort={sort === 'date' ? 'desc' : undefined}
            to={getSortLocation('date')}
          >
            {t('Last Seen')}
          </Table.HeaderCell>
          <Table.HeaderCell
            align="right"
            sort={sort === 'count' ? 'desc' : undefined}
            to={getSortLocation('count')}
          >
            {t('Count')}
          </Table.HeaderCell>
          <Table.HeaderCell align="right">{t('Share')}</Table.HeaderCell>
          <Table.HeaderCell aria-label={t('Actions')} />
        </Table.HeaderRow>
      }
    >
      {children}
    </Table>
  );
}
