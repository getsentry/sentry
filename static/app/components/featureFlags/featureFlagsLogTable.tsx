import {useCallback, type ReactNode} from 'react';
import styled from '@emotion/styled';
import {parseAsString, useQueryState} from 'nuqs';

import {Pagination} from '@sentry/scraps/pagination';

import {useAnalyticsArea} from 'sentry/components/analyticsArea';
import {DataGrid} from 'sentry/components/tables/dataGrid';
import type {GridColumnOrder} from 'sentry/components/tables/dataGrid/types';
import {t} from 'sentry/locale';
import {trackAnalytics} from 'sentry/utils/analytics';
import {FIELD_FORMATTERS} from 'sentry/utils/discover/fieldRenderers';
import {getPaginationProps} from 'sentry/utils/pagination';
import {useOrganization} from 'sentry/utils/useOrganization';

import {getFlagActionLabel, type RawFlag} from './utils';

export type ColumnKey = 'provider' | 'flag' | 'action' | 'createdAt';

interface FeatureFlagsLogTableProps {
  columns: Array<GridColumnOrder<ColumnKey>>;
  error: Error | null;
  flags: RawFlag[];
  isPending: boolean;
  pageLinks: string | null;
  cursorKeyName?: string;
  emptyMessage?: ReactNode;
  highlightedRowKey?: number;
  onResizeColumn?: (columnIndex: number, nextColumn: GridColumnOrder<ColumnKey>) => void;
  onRowMouseOut?: (dataRow: RawFlag, key: number) => void;
  onRowMouseOver?: (dataRow: RawFlag, key: number) => void;
}

export function FeatureFlagsLogTable({
  columns,
  cursorKeyName = 'cursor',
  emptyMessage,
  flags,
  isPending,
  error,
  pageLinks,
  onResizeColumn,
  onRowMouseOver,
  onRowMouseOut,
  highlightedRowKey,
}: FeatureFlagsLogTableProps) {
  const organization = useOrganization();
  const analyticsArea = useAnalyticsArea();
  const [, setCursor] = useQueryState(
    cursorKeyName,
    parseAsString.withOptions({history: 'push'})
  );

  const handlePageChange = useCallback(
    (cursor: string | undefined, delta: -1 | 1) => {
      trackAnalytics('flags.logs-paginated', {
        direction: delta === -1 ? 'prev' : 'next',
        organization,
        surface: analyticsArea,
      });
      void setCursor(cursor ?? null);
    },
    [analyticsArea, organization, setCursor]
  );

  return (
    <div>
      <DataGrid
        error={error}
        isLoading={isPending}
        data={flags ?? []}
        columnOrder={columns}
        emptyMessage={emptyMessage}
        fit="max-content"
        grid={{renderBodyCell, onResizeColumn}}
        onRowMouseOver={onRowMouseOver}
        onRowMouseOut={onRowMouseOut}
        highlightedRowKey={highlightedRowKey}
        data-test-id="audit-log-table"
      />

      <PaginationNoMargin
        {...getPaginationProps(pageLinks)}
        onCursor={handlePageChange}
      />
    </div>
  );
}

function renderBodyCell(
  column: GridColumnOrder<ColumnKey>,
  dataRow: RawFlag,
  _rowIndex: number,
  _columnIndex: number
) {
  switch (column.key) {
    case 'flag':
      return <code>{dataRow.flag}</code>;
    case 'provider':
      return dataRow.provider || t('unknown');
    case 'createdAt':
      return FIELD_FORMATTERS.date.renderFunc('createdAt', dataRow);
    case 'action': {
      return getFlagActionLabel(dataRow.action);
    }
    default:
      return dataRow[column.key];
  }
}

const PaginationNoMargin = styled(Pagination)`
  margin: 0;
`;
