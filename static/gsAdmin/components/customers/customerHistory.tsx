import {Fragment, useState} from 'react';
import styled from '@emotion/styled';
import {useQuery} from '@tanstack/react-query';
import moment from 'moment-timezone';

import {Stack, Container} from '@sentry/scraps/layout';
import {Pagination} from '@sentry/scraps/pagination';
import {Table} from '@sentry/scraps/table';
import {Text} from '@sentry/scraps/text';

import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {Panel} from 'sentry/components/panels/panel';
import {DataCategory} from 'sentry/types/core';
import {apiOptions, selectJsonWithHeaders} from 'sentry/utils/api/apiOptions';
import {oxfordizeArray} from 'sentry/utils/oxfordizeArray';
import {getPaginationProps} from 'sentry/utils/pagination';

import {RESERVED_BUDGET_QUOTA} from 'getsentry/constants';
import type {BillingHistory, ReservedBudgetMetricHistory} from 'getsentry/types';
import {
  displayPriceWithCents,
  formatReservedWithUnits,
  formatUsageWithUnits,
} from 'getsentry/utils/billing';
import {getPlanCategoryName, sortCategories} from 'getsentry/utils/dataCategory';
import {formatCurrency} from 'getsentry/utils/formatCurrency';
import {receiptAsHistory, type ReceiptWithUsage} from 'getsentry/utils/receiptUsage';

type Props = {
  orgId: string;
  inPanel?: boolean | React.ComponentType<{children?: React.ReactNode}>;
};

/**
 * The periods of an org, legacy or migrated, from what billed each period: the
 * open period from `/history/current/`, then each receipt that bills usage,
 * newest first, with its usage table. Legacy invoicing stops at the period an
 * org migrates in, and the receipts list both systems' invoices. Each page of
 * receipts is one request; the open period sits above the first.
 */
export function CustomerHistory({orgId, inPanel}: Props) {
  const [cursor, setCursor] = useState<string | undefined>(undefined);
  const current = useQuery(
    apiOptions.as<BillingHistory>()('/customers/$organizationIdOrSlug/history/current/', {
      path: {organizationIdOrSlug: orgId},
      staleTime: 0,
    })
  );
  const receipts = useQuery({
    ...apiOptions.as<ReceiptWithUsage[]>()('/customers/$organizationIdOrSlug/invoices/', {
      path: {organizationIdOrSlug: orgId},
      query: {per_page: 10, cursor, usage: '1'},
      staleTime: 0,
    }),
    select: selectJsonWithHeaders,
  });
  const pageLinks = receipts.data?.headers.Link;
  // The open period sits above the first page only. Previous goes back to it
  // with a cursor, so the list's links tell: the first page has no previous
  // page. Staff can mark an org migrated before it has a contract, and then
  // there is no open period.
  const isFirstPage =
    cursor === undefined || getPaginationProps(pageLinks).previous?.disabled === true;
  const openPeriod = isFirstPage ? current.data : undefined;

  return (
    <HistoryTable
      inPanel={inPanel}
      isPending={receipts.isPending}
      isError={receipts.isError}
      onRetry={receipts.refetch}
      pageLinks={pageLinks}
      onCursor={setCursor}
      // A contract's plan id is its package's, which means nothing here.
      openPeriod={openPeriod && {...openPeriod, plan: ''}}
      rows={receipts.data?.json.map(receipt => ({
        ...receiptAsHistory(receipt),
        // Name the categories as the open period's plan does.
        planDetails: current.data?.planDetails,
      }))}
      columns={[
        {key: 'period', label: 'Period'},
        {key: 'onDemand', label: 'Pay-as-you-go', width: 200, align: 'right'},
        {key: 'reserved', label: 'Reserved', width: 200, align: 'right'},
        {key: 'gifted', label: 'Gifted', width: 200, align: 'right'},
        {key: 'usage', label: 'Usage', width: 200, align: 'right'},
      ]}
      columnsForRow={(row: BillingHistory) => {
        const sortedCategories = sortCategories(row.categories);
        const reservedBudgets = row.reservedBudgets ?? [];
        const reservedBudgetMetricHistories: Record<string, ReservedBudgetMetricHistory> =
          {};
        const reservedBudgetNameMapping: Record<string, string> = {};

        // in _admin, always use DS names regardless of whether DS was actually used in the period
        // if DS is available (ie. when stored spans are billed)
        const shouldUseDynamicSamplingNames = row.planDetails
          ? DataCategory.SPANS_INDEXED in row.planDetails.planCategories
          : false;

        const displayOptions = {
          capitalize: false,
          hadCustomDynamicSampling: shouldUseDynamicSamplingNames,
        };

        reservedBudgets.forEach(budget => {
          const categoryNames: string[] = [];
          Object.entries(budget.categories).forEach(([category, history]) => {
            reservedBudgetMetricHistories[category] = history;
            categoryNames.push(
              getPlanCategoryName({
                plan: row.planDetails,
                category: category as DataCategory,
                ...displayOptions,
              })
            );
          });
          reservedBudgetNameMapping[budget.id] = oxfordizeArray(categoryNames);
        });

        return [
          <Table.RowCell key="period" direction="column" align="start" gap="xs">
            {moment(row.periodStart).format('ll')} › {moment(row.periodEnd).format('ll')}
            <Text size="xs">
              {[row.plan, row.planName].filter(Boolean).join(' — ')}
              {row.isCurrent && (
                <span>
                  {' '}
                  — <strong>Current</strong>
                </span>
              )}
            </Text>
          </Table.RowCell>,
          <Table.RowCell key="onDemand" justify="end">
            <Text align="right">
              {formatCurrency(row.onDemandSpend)} /{' '}
              {row.onDemandMaxSpend === -1
                ? 'unlimited'
                : formatCurrency(row.onDemandMaxSpend)}
            </Text>
          </Table.RowCell>,
          <Table.RowCell key="reserved" justify="end">
            <Stack gap="xs" align="end">
              {sortedCategories
                .filter(({reserved}) => reserved !== RESERVED_BUDGET_QUOTA)
                .map(({category, reserved, reservedUnknown}) => (
                  <div key={category}>
                    {reservedUnknown ? '—' : formatReservedWithUnits(reserved, category)}
                    <Container as="span" marginLeft="xs">
                      {getPlanCategoryName({
                        plan: row.planDetails,
                        category,
                        ...displayOptions,
                      })}
                    </Container>
                  </div>
                ))}
              {reservedBudgets.map(budget => {
                return (
                  <div key={budget.id}>
                    {displayPriceWithCents({cents: budget.reservedBudget})} for
                    <Container as="span" marginLeft="xs">
                      {reservedBudgetNameMapping[budget.id]!}
                    </Container>
                  </div>
                );
              })}
            </Stack>
          </Table.RowCell>,
          <Table.RowCell key="gifted" justify="end">
            <Stack gap="xs" align="end">
              {sortedCategories
                .filter(category => category.reserved !== RESERVED_BUDGET_QUOTA)
                .map(({category, free}) => (
                  <div key={category}>
                    {formatReservedWithUnits(free, category, {isGifted: true})}
                    <Container as="span" marginLeft="xs">
                      {getPlanCategoryName({
                        plan: row.planDetails,
                        category,
                        ...displayOptions,
                      })}
                    </Container>
                  </div>
                ))}
              {reservedBudgets.map(budget => {
                return (
                  <div key={budget.id}>
                    {displayPriceWithCents({cents: budget.freeBudget})} for
                    <Container as="span" marginLeft="xs">
                      {reservedBudgetNameMapping[budget.id]!}
                    </Container>
                  </div>
                );
              })}
            </Stack>
          </Table.RowCell>,
          <Table.RowCell key="usage" justify="end">
            <Stack gap="xs" align="end">
              {sortedCategories.map(({category, usage}) => (
                <div key={category}>
                  {formatUsageWithUnits(usage, category, {useUnitScaling: true})}
                  <Container as="span" marginLeft="xs">
                    {getPlanCategoryName({
                      plan: row.planDetails,
                      category,
                      ...displayOptions,
                    })}
                  </Container>
                  {reservedBudgetMetricHistories[category] && (
                    <span>
                      {' ('}
                      {displayPriceWithCents({
                        cents: reservedBudgetMetricHistories[category].reservedSpend,
                      })}
                      {')'}
                    </span>
                  )}
                </div>
              ))}
            </Stack>
          </Table.RowCell>,
        ];
      }}
    />
  );
}

type Column = {
  key: string;
  label: string;
  align?: React.ComponentProps<typeof Table.HeaderCell>['align'];
  width?: number;
};

type HistoryTableProps = {
  columns: Column[];
  columnsForRow: (row: BillingHistory) => React.ReactNode[];
  isError: boolean;
  isPending: boolean;
  onCursor: (cursor: string | undefined) => void;
  onRetry: () => void;
  inPanel?: Props['inPanel'];
  openPeriod?: BillingHistory;
  pageLinks?: string;
  rows?: BillingHistory[];
};

/**
 * The panel's table: the open period above a page of billed periods, then the
 * page links.
 */
function HistoryTable({
  columns,
  columnsForRow,
  inPanel,
  isError,
  isPending,
  onCursor,
  onRetry,
  openPeriod,
  pageLinks,
  rows,
}: HistoryTableProps) {
  let body: React.ReactNode;
  if (isPending) {
    body = (
      <Table.Empty>
        <LoadingIndicator />
      </Table.Empty>
    );
  } else if (isError) {
    body = (
      <Table.Empty>
        <LoadingError onRetry={onRetry} />
      </Table.Empty>
    );
  } else if (!openPeriod && !rows?.length) {
    body = <Table.Empty>No results</Table.Empty>;
  } else {
    body = (
      <Fragment>
        {openPeriod && <TopAlignedRow>{columnsForRow(openPeriod)}</TopAlignedRow>}
        {rows?.map(row => (
          <TopAlignedRow key={row.id}>{columnsForRow(row)}</TopAlignedRow>
        ))}
      </Fragment>
    );
  }

  const table = (
    <PanelBodyTable
      aria-label="Usage"
      columns={columns.map(column => ({
        key: column.key,
        width: column.width
          ? 'minmax(min-content, max-content)'
          : 'minmax(min-content, auto)',
      }))}
      scrollable
      header={
        <Table.HeaderRow>
          {columns.map(column => (
            <Table.HeaderCell
              key={column.key}
              align={column.align}
              style={column.width ? {minWidth: column.width} : undefined}
            >
              {column.label}
            </Table.HeaderCell>
          ))}
        </Table.HeaderRow>
      }
    >
      {body}
    </PanelBodyTable>
  );
  const CustomPanel = inPanel;

  return (
    <Fragment>
      {CustomPanel && CustomPanel !== true ? (
        <CustomPanel>{table}</CustomPanel>
      ) : (
        <Panel>{table}</Panel>
      )}
      {pageLinks && (
        <Container marginBottom="2xl">
          <Pagination {...getPaginationProps(pageLinks)} onCursor={onCursor} />
        </Container>
      )}
    </Fragment>
  );
}

// Like the rows of the legacy list, whose cells line up at the top.
function TopAlignedRow({children}: {children: React.ReactNode}) {
  return <Table.Row style={{alignItems: 'start'}}>{children}</Table.Row>;
}

// The panel draws the border, and its header sits above the table.
const PanelBodyTable = styled(Table)`
  border: none;
  border-top-left-radius: 0;
  border-top-right-radius: 0;
`;
