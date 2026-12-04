import {Container} from '@sentry/scraps/layout';
import {TableCore, type TableColumnConfig} from '@sentry/scraps/table';
import {Text} from '@sentry/scraps/text';

function ExampleTable({columns}: {columns: TableColumnConfig[]}) {
  return (
    <Text as="div">
      <Container padding="md" width="100%">
        <TableCore columns={columns}>
          <TableCore.Head>
            <TableCore.Row>
              {columns.map(column => (
                <TableCore.HeadCell key={column.key}>
                  <Container padding="md">
                    <Text bold>{column.key}</Text>
                  </Container>
                </TableCore.HeadCell>
              ))}
            </TableCore.Row>
          </TableCore.Head>
          <TableCore.Body>
            {[1, 2].map(row => (
              <TableCore.Row key={row}>
                {columns.map(column => (
                  <TableCore.Cell key={column.key}>
                    <Container padding="md" borderBottomColor="secondary">
                      {column.key} {row}
                    </Container>
                  </TableCore.Cell>
                ))}
              </TableCore.Row>
            ))}
            <TableCore.Status>
              <Container padding="md">Full-width status row</Container>
            </TableCore.Status>
          </TableCore.Body>
        </TableCore>
      </Container>
    </Text>
  );
}

describe('Table column visibility', () => {
  it.snapshot(
    'all columns visible',
    () => (
      <ExampleTable
        columns={[{key: 'name', width: 120}, {key: 'age', width: 150}, {key: 'count'}]}
      />
    ),
    {viewport: 400, tags: {area: 'core'}}
  );

  it.snapshot(
    'hides cells in the middle column',
    () => (
      <ExampleTable
        columns={[
          {key: 'name', width: {zero: 120, xl: 200}},
          {key: 'age', visible: {xl: true}, width: 150},
          {key: 'count'},
        ]}
      />
    ),
    {viewport: 400, tags: {area: 'core'}}
  );

  it.snapshot(
    'keeps columns declared only at wider breakpoints hidden at the base',
    () => <ExampleTable columns={[{key: 'name'}, {key: 'age', visible: {xl: true}}]} />,
    {viewport: 400, tags: {area: 'core'}}
  );

  it.snapshot(
    'keeps a full-width row visible when the first column is hidden',
    () => (
      <ExampleTable
        columns={[
          {key: 'name', visible: false, width: 120},
          {key: 'age', width: 150},
          {key: 'count'},
        ]}
      />
    ),
    {viewport: 400, tags: {area: 'core'}}
  );
});
