import type {ComponentProps} from 'react';

import {Container} from '@sentry/scraps/layout';
import {Table} from '@sentry/scraps/table';
import {Text} from '@sentry/scraps/text';

function ExampleTable(
  props: Pick<ComponentProps<typeof Table>, 'density' | 'maxHeight' | 'scrollable'>
) {
  return (
    <Text as="div">
      <Container padding="md" width="480px">
        <Table
          columns={[
            {key: 'name', width: '1fr'},
            {key: 'count', width: '1fr'},
          ]}
          header={
            <Table.HeaderRow>
              <Table.HeaderCell align="center">Name</Table.HeaderCell>
              <Table.HeaderCell align="right">Count</Table.HeaderCell>
            </Table.HeaderRow>
          }
          {...props}
        >
          {Array.from({length: 6}, (_, index) => (
            <Table.Row key={index}>
              <Table.RowCell>Item {index + 1}</Table.RowCell>
              <Table.RowCell justify="end">{index + 1}</Table.RowCell>
            </Table.Row>
          ))}
        </Table>
      </Container>
    </Text>
  );
}

function SortableTable({control}: {control: 'button' | 'link'}) {
  return (
    <Text as="div">
      <Container padding="md" width="480px">
        <Table
          columns={[
            {key: 'name', width: '1fr'},
            {key: 'count', width: '1fr'},
          ]}
          header={
            <Table.HeaderRow>
              <Table.HeaderCell
                {...(control === 'link' ? {to: '/sorted/'} : {handleSortClick: () => {}})}
                sort="asc"
              >
                Name
              </Table.HeaderCell>
              <Table.HeaderCell>Count</Table.HeaderCell>
            </Table.HeaderRow>
          }
        >
          <Table.Row>
            <Table.RowCell>Item 1</Table.RowCell>
            <Table.RowCell>1</Table.RowCell>
          </Table.Row>
        </Table>
      </Container>
    </Text>
  );
}

describe('SimpleTable', () => {
  it.snapshot.each(['default', 'compressed', 'comfortable'] as const)(
    '%s density',
    density => <ExampleTable density={density} />,
    density => ({tags: {density, area: 'core'}})
  );

  it.snapshot('scrollable with capped height', () => (
    <ExampleTable scrollable maxHeight="200px" />
  ));

  it.snapshot('clipped with capped height', () => <ExampleTable maxHeight="200px" />);

  it.snapshot.each(['button', 'link'] as const)(
    '%s header hovered',
    control => <SortableTable control={control} />,
    control => ({
      interaction: {hover: control === 'link' ? 'th a' : 'th button'},
      tags: {area: 'core'},
    })
  );

  it.snapshot.each(['button', 'link'] as const)(
    '%s header pressed',
    control => <SortableTable control={control} />,
    control => ({
      interaction: {active: control === 'link' ? 'th a' : 'th button'},
      tags: {area: 'core'},
    })
  );

  it.snapshot(
    'custom header cell beside a truncated header cell',
    () => (
      <Text as="div">
        <Container padding="md" width="320px">
          <Table
            columns={[
              {key: 'truncated', width: '1fr'},
              {key: 'custom', width: '1fr'},
            ]}
            header={
              <Table.HeaderRow>
                <Table.HeaderCell>A long header that truncates</Table.HeaderCell>
                <Table.CustomHeaderCell>
                  <Container padding="md">A long custom header that wraps</Container>
                </Table.CustomHeaderCell>
              </Table.HeaderRow>
            }
          >
            <Table.Row>
              <Table.RowCell>1</Table.RowCell>
              <Table.RowCell>2</Table.RowCell>
            </Table.Row>
          </Table>
        </Container>
      </Text>
    ),
    {tags: {area: 'core'}}
  );
});
