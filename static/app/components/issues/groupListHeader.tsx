import {Table} from '@sentry/scraps/table';

import {
  StreamGroupHeaderCell,
  StreamGroupHeaderRow,
  type StreamGroupColumn,
} from 'sentry/components/stream/groupColumns';

type Props = {columns: StreamGroupColumn[]; square?: boolean};

export function GroupListHeader({columns, square}: Props) {
  return (
    <Table.Head>
      <StreamGroupHeaderRow square={square}>
        {columns.map(column => (
          <StreamGroupHeaderCell key={column.key} column={column} />
        ))}
      </StreamGroupHeaderRow>
    </Table.Head>
  );
}
