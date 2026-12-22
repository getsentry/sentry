import styled from '@emotion/styled';

import {DateTime} from '@sentry/scraps/dateTime';
import {Table, type TableColumnConfig} from '@sentry/scraps/table';

import {t} from 'sentry/locale';
import type {RelayActivity} from 'sentry/types/relay';

type Props = {activities: RelayActivity[]};

export function ActivityList({activities}: Props) {
  return (
    <Table
      columns={ACTIVITY_COLUMNS}
      header={
        <Table.HeaderRow>
          <Table.HeaderCell>{t('Version')}</Table.HeaderCell>
          <Table.HeaderCell>{t('First Used')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Last Used')}</Table.HeaderCell>
        </Table.HeaderRow>
      }
    >
      {activities.map(({relayId, version, firstSeen, lastSeen}) => {
        return (
          <Table.Row key={relayId}>
            <Table.RowCell>
              <Version>{version}</Version>
            </Table.RowCell>
            <Table.RowCell>
              <DateTime date={firstSeen} />
            </Table.RowCell>
            <Table.RowCell>
              <DateTime date={lastSeen} />
            </Table.RowCell>
          </Table.Row>
        );
      })}
    </Table>
  );
}

const ACTIVITY_COLUMNS: TableColumnConfig[] = [
  {key: 'version', width: 'minmax(max-content, 2fr)'},
  {key: 'firstSeen', width: 'minmax(max-content, 1fr)'},
  {key: 'lastSeen', width: 'minmax(max-content, 1fr)'},
];

const Version = styled('div')`
  font-variant-numeric: tabular-nums;
`;
