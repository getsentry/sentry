import styled from '@emotion/styled';
import {IconStack} from '@sentry/icons/stack';

import {Flex, Stack} from '@sentry/scraps/layout';
import {Table} from '@sentry/scraps/table';
import {Text} from '@sentry/scraps/text';

import {ResultGrid} from 'sentry/components/resultGrid';

import {PageHeader} from 'admin/components/pageHeader';

export interface SerializedOption {
  fieldType: 'bool' | 'rate';
  name: string;
  value: string | boolean | number;
  groupingInfo?: {name: string; order: number};
}

/**
 * The endpoint sorts options by group, then by order within the group, so a
 * group renders as one row, on its first member, listing every member's value.
 */
function getRow(row: SerializedOption, allRows: SerializedOption[]) {
  if (!row.groupingInfo) {
    return [
      <Table.RowCell key="name">{row.name}</Table.RowCell>,
      <Table.RowCell key="value" justify="end">
        <OptionValue option={row} />
      </Table.RowCell>,
    ];
  }

  if (row.groupingInfo.order !== 0) {
    return [];
  }

  const groupName = row.groupingInfo.name;
  const members = allRows.filter(option => option.groupingInfo?.name === groupName);

  return [
    <Table.RowCell key="name">
      <Flex as="span" align="center" gap="md">
        {groupName} <IconStack size="xs" />
      </Flex>
    </Table.RowCell>,
    <Table.RowCell key="value" justify="end">
      <Stack align="end" gap="xs">
        {members.map(member => (
          <Flex key={member.name} align="baseline" gap="md">
            <Text variant="muted">{member.name}</Text>
            <OptionValue option={member} />
          </Flex>
        ))}
      </Stack>
    </Table.RowCell>,
  ];
}

function OptionValue({option}: {option: SerializedOption}) {
  return (
    <Flex align="center" gap="md">
      {option.fieldType === 'rate' && typeof option.value === 'number' ? (
        <FormattedValue>{`(${option.value * 100}%)`}</FormattedValue>
      ) : null}
      <span>{JSON.stringify(option.value)}</span>
    </Flex>
  );
}

export function Options() {
  return (
    <div>
      <PageHeader title="Options" />
      <ResultGrid
        inPanel
        path="/_admin/options/"
        endpoint="/_admin/options/"
        columns={[
          {key: 'name', label: 'Option Name'},
          {key: 'value', label: 'Option Value', align: 'right'},
        ]}
        columnsForRow={getRow}
        hasSearch
      />
    </div>
  );
}

const FormattedValue = styled('span')`
  color: ${p => p.theme.colors.gray500};
  opacity: 0.5;
`;
