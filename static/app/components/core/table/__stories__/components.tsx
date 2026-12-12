import {Fragment, useState} from 'react';
import styled from '@emotion/styled';

import {Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {Table, type SortDirection, type TableColumnConfig} from '@sentry/scraps/table';
import {Text} from '@sentry/scraps/text';

const DENSITIES = ['compressed', 'default', 'comfortable'] as const;

const DATA = [
  {name: 'Row A', monitors: 1, action: 'Email'},
  {name: 'Row B', monitors: 3, action: 'Slack'},
  {name: 'Row C', monitors: 4, action: 'PagerDuty'},
];

const COLUMNS: TableColumnConfig[] = [
  {key: 'name', width: '1fr'},
  {key: 'monitors', width: '1fr'},
  {key: 'action', width: '1fr'},
];

const RESIZABLE_COLUMNS: TableColumnConfig[] = [
  {key: 'name', resizable: true, width: 240},
  {key: 'monitors', resizable: true, width: 160},
  {key: 'action'},
];

const RESPONSIVE_COLUMNS: TableColumnConfig[] = [
  {key: 'name', width: '2fr'},
  {key: 'monitors', visible: {'2xs': true}, width: 'min-content'},
  {key: 'action', visible: {lg: true}, width: {zero: 'auto', lg: '256px'}},
];

const HEADER = (
  <Table.HeaderRow>
    <Table.HeaderCell>Name</Table.HeaderCell>
    <Table.HeaderCell>Monitors</Table.HeaderCell>
    <Table.HeaderCell>Action</Table.HeaderCell>
  </Table.HeaderRow>
);

const ROWS = DATA.map(row => (
  <Table.Row key={row.name}>
    <Table.RowCell>{row.name}</Table.RowCell>
    <Table.RowCell>{row.monitors}</Table.RowCell>
    <Table.RowCell>{row.action}</Table.RowCell>
  </Table.Row>
));

export function OverviewDemo() {
  return (
    <Table columns={COLUMNS} header={HEADER}>
      {ROWS}
    </Table>
  );
}

export function StatusDemo() {
  return (
    <Stack gap="xl" width="100%">
      <Table columns={COLUMNS} header={HEADER}>
        <Table.Empty>No data</Table.Empty>
      </Table>
      <Table columns={COLUMNS} header={HEADER}>
        <Table.Loading />
      </Table>
      <Table columns={COLUMNS} header={HEADER}>
        <Table.Error message="Failed to load automations." onRetry={() => {}} />
      </Table>
    </Stack>
  );
}

export function ClickableRowDemo() {
  return (
    <Table columns={COLUMNS} header={HEADER}>
      <Table.Row>
        <Table.RowCell>
          <RowLink to="#" onClick={event => event.preventDefault()}>
            Clickable row
          </RowLink>
        </Table.RowCell>
        <Table.RowCell>1</Table.RowCell>
        <Table.RowCell>Email</Table.RowCell>
      </Table.Row>
    </Table>
  );
}

export function AlignmentDemo() {
  return (
    <Table
      columns={COLUMNS}
      header={
        <Table.HeaderRow>
          <Table.HeaderCell>Name</Table.HeaderCell>
          <Table.HeaderCell align="center">Action</Table.HeaderCell>
          <Table.HeaderCell align="right">Monitors</Table.HeaderCell>
        </Table.HeaderRow>
      }
    >
      {DATA.map(row => (
        <Table.Row key={row.name}>
          <Table.RowCell>{row.name}</Table.RowCell>
          <Table.RowCell justify="center">{row.action}</Table.RowCell>
          <Table.RowCell justify="end">{row.monitors}</Table.RowCell>
        </Table.Row>
      ))}
    </Table>
  );
}

export function SortableDemo() {
  const [sort, setSort] = useState<SortDirection>('asc');
  const rows = DATA.toSorted((a, b) =>
    sort === 'asc' ? a.monitors - b.monitors : b.monitors - a.monitors
  );

  return (
    <Table
      columns={COLUMNS}
      header={
        <Table.HeaderRow>
          <Table.HeaderCell>Name</Table.HeaderCell>
          <Table.HeaderCell
            handleSortClick={() => setSort(sort === 'asc' ? 'desc' : 'asc')}
            sort={sort}
          >
            Monitors
          </Table.HeaderCell>
          <Table.HeaderCell>Action</Table.HeaderCell>
        </Table.HeaderRow>
      }
    >
      {rows.map(row => (
        <Table.Row key={row.name}>
          <Table.RowCell>{row.name}</Table.RowCell>
          <Table.RowCell>{row.monitors}</Table.RowCell>
          <Table.RowCell>{row.action}</Table.RowCell>
        </Table.Row>
      ))}
    </Table>
  );
}

export function DensityDemo() {
  return (
    <Stack gap="xl" width="100%">
      {DENSITIES.map(density => (
        <Fragment key={density}>
          <Text monospace>{density}</Text>
          <Table columns={COLUMNS} density={density} header={HEADER}>
            {ROWS}
          </Table>
        </Fragment>
      ))}
    </Stack>
  );
}

export function ResizableDemo() {
  return (
    <Table
      columns={RESIZABLE_COLUMNS}
      header={
        <Table.HeaderRow>
          <Table.HeaderCell columnIndex={0}>Name</Table.HeaderCell>
          <Table.HeaderCell columnIndex={1}>Monitors</Table.HeaderCell>
          <Table.HeaderCell columnIndex={2}>Action</Table.HeaderCell>
        </Table.HeaderRow>
      }
    >
      {ROWS}
    </Table>
  );
}

export function ResponsiveDemo() {
  return (
    <Table columns={RESPONSIVE_COLUMNS} header={HEADER}>
      {ROWS}
    </Table>
  );
}

const RowLink = styled(Link)`
  ${Table.rowLinkStyle}
`;
