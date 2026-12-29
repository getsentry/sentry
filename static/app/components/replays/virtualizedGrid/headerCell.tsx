import type {ReactNode} from 'react';
import styled from '@emotion/styled';
import {IconInfo} from '@sentry/icons/info';

import {Table} from '@sentry/scraps/table';
import {Tooltip} from '@sentry/scraps/tooltip';

import type {ColumnAlign} from 'sentry/components/tables/sortableHeaderCell';
import {t} from 'sentry/locale';

type BaseRecord = Record<string, unknown>;
export interface SortConfig<RecordType extends BaseRecord> {
  asc: boolean;
  by: keyof RecordType | string;
  getValue: (row: RecordType) => any;
}

type Props<SortableRecord extends BaseRecord> = {
  align: undefined | ColumnAlign;
  field: string;
  handleSort: (fieldName: string) => void;
  label: ReactNode;
  sortConfig: SortConfig<SortableRecord>;
  tooltipTitle: undefined | ReactNode;
};

const StyledIconInfo = styled(IconInfo)`
  margin-left: ${p => p.theme.space.xs};
  margin-top: 1px;
  vertical-align: text-top;
`;

function CatchClicks({children}: {children: ReactNode}) {
  return <div onClick={e => e.stopPropagation()}>{children}</div>;
}

export function HeaderCell<T extends BaseRecord>({
  align,
  field,
  handleSort,
  label,
  sortConfig,
  tooltipTitle,
}: Props<T>) {
  return (
    <Table.HeaderCell
      align={align}
      handleSortClick={() => handleSort(field)}
      sort={sortConfig.by === field ? (sortConfig.asc ? 'asc' : 'desc') : undefined}
    >
      {label}
      {tooltipTitle ? (
        <Tooltip
          aria-label={t('Column details')}
          title={<CatchClicks>{tooltipTitle}</CatchClicks>}
        >
          <StyledIconInfo size="xs" />
        </Tooltip>
      ) : null}
    </Table.HeaderCell>
  );
}
