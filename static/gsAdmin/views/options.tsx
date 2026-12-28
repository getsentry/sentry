import styled from '@emotion/styled';

import {Flex} from '@sentry/scraps/layout';
import {Table} from '@sentry/scraps/table';

import {ResultGrid} from 'sentry/components/resultGrid';

import {PageHeader} from 'admin/components/pageHeader';

export interface SerializedOption {
  fieldType: 'bool' | 'rate';
  name: string;
  value: string | boolean | number;
}

function getRow(option: SerializedOption) {
  return [
    <Table.RowCell key="name">{option.name}</Table.RowCell>,
    <Table.RowCell key="value" justify="end">
      <Flex align="center" gap="md">
        {option.fieldType === 'rate' && typeof option.value === 'number' ? (
          <FormattedValue>{`(${option.value * 100}%)`}</FormattedValue>
        ) : null}
        <span>{JSON.stringify(option.value)}</span>
      </Flex>
    </Table.RowCell>,
  ];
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
