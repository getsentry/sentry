import type {ComponentProps, ReactNode} from 'react';
import {Fragment} from 'react';
import styled from '@emotion/styled';
import type {UseInfiniteQueryResult} from '@tanstack/react-query';

import {Flex, type FlexProps} from '@sentry/scraps/layout';
import {Table, TABLE_HEADER_ROW_HEIGHT, useTableElement} from '@sentry/scraps/table';

import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {useVirtualRows} from 'sentry/components/tables/useVirtualRows';

function Body<TData = unknown, TSelect = unknown>({
  children,
  estimateSize,
  queryResult,
  select,
}: {
  children: (item: TSelect) => ReactNode;
  estimateSize: () => number;
  queryResult: UseInfiniteQueryResult<TData>;
  select: (data: TData | undefined) => TSelect[];
}) {
  const tableRef = useTableElement();
  const selectedData = select(queryResult.data);
  const {paddingBottom, paddingTop, virtualItems, virtualizer} = useVirtualRows({
    count: selectedData.length,
    estimateSize,
    getScrollElement: () => tableRef.current,
  });

  return (
    <VirtualBody style={{paddingBottom, paddingTop}}>
      {virtualItems.map(virtualItem => {
        const item = selectedData[virtualItem.index];

        return item === undefined ? null : (
          <Table.Row
            key={virtualItem.index}
            data-index={virtualItem.index}
            ref={virtualizer.measureElement}
          >
            {children(item)}
          </Table.Row>
        );
      })}
    </VirtualBody>
  );
}

function LoadingRow({queryResult}: {queryResult: UseInfiniteQueryResult}) {
  return queryResult.isFetchingNextPage ? (
    <LoadingBody>
      <Table.Row>
        <Table.RowCell column="1 / -1" justify="center" padding="md">
          <LoadingIndicator mini />
        </Table.RowCell>
      </Table.Row>
    </LoadingBody>
  ) : null;
}

function InfiniteTableRoot(
  props: Pick<ComponentProps<typeof Table>, 'children' | 'columns' | 'style'>
) {
  return <StyledTable {...props} customSections scrollable />;
}

function HeaderCellRemaining(props: FlexProps<'td'>) {
  return (
    <Flex
      as="td"
      role="cell"
      align="center"
      column="2 / -1"
      gap="md"
      padding="0 xl"
      {...props}
    />
  );
}

function HeaderBanner({children}: {children: ReactNode}) {
  return (
    <HeaderBannerBody>
      <Table.FullWidthRow>{children}</Table.FullWidthRow>
    </HeaderBannerBody>
  );
}

function Status({children}: {children: ReactNode}) {
  return (
    <Table.Body>
      <Table.Empty>{children}</Table.Empty>
    </Table.Body>
  );
}

const StyledTable = styled(Table)`
  align-content: start;
  flex: 1;
  min-height: 0;
`;

const VirtualBody = styled(Table.Body)`
  align-content: start;
`;

const HeaderBannerBody = styled(Table.Body)`
  position: sticky;
  top: ${TABLE_HEADER_ROW_HEIGHT.default}px;
  z-index: ${p => p.theme.zIndex.initial};
`;

const LoadingBody = styled(Table.Body)`
  background: ${p => p.theme.tokens.background.primary};
  border-top: 1px solid ${p => p.theme.tokens.border.primary};
`;

export const InfiniteTable = {
  Table: InfiniteTableRoot,
  Head: Table.Head,
  Header: Table.HeaderRow,
  HeaderBanner,
  HeaderCell: Table.HeaderCell,
  HeaderCellRemaining,
  Body,
  LoadingRow,
  Row: Fragment,
  RowCell: Table.RowCell,
  Status,
};
