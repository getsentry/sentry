import {Fragment, useState} from 'react';
import styled from '@emotion/styled';
import {useQuery} from '@tanstack/react-query';
import moment from 'moment-timezone';

import {Stack, Container} from '@sentry/scraps/layout';
import {Pagination} from '@sentry/scraps/pagination';
import {Table, type TableColumnConfig} from '@sentry/scraps/table';
import {Text} from '@sentry/scraps/text';

import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {Panel} from 'sentry/components/panels/panel';
import {ResultGrid} from 'sentry/components/resultGrid';
import {DataCategory} from 'sentry/types/core';
import {apiOptions, selectJsonWithHeaders} from 'sentry/utils/api/apiOptions';
import {oxfordizeArray} from 'sentry/utils/oxfordizeArray';
import {getPaginationProps} from 'sentry/utils/pagination';

import {RESERVED_BUDGET_QUOTA} from 'getsentry/constants';
import type {
  BillingHistory,
  InvoiceBase,
  Plan,
  ReservedBudgetMetricHistory,
} from 'getsentry/types';
import {
  displayPriceWithCents,
  formatReservedWithUnits,
  formatUsageWithUnits,
} from 'getsentry/utils/billing';
import {getPlanCategoryName, sortCategories} from 'getsentry/utils/dataCategory';
import {formatCurrency} from 'getsentry/utils/formatCurrency';
import type {InvoiceUsage} from 'getsentry/views/invoiceDetails/usage';

type Props = Partial<React.ComponentProps<typeof ResultGrid>> & {
  orgId: string;
  hasMigratedToBillingPlatform?: boolean;
};

const COLUMNS = [
  {key: 'period', label: 'Period'},
  {key: 'onDemand', label: 'Pay-as-you-go', width: 200, align: 'right'},
  {key: 'reserved', label: 'Reserved', width: 200, align: 'right'},
  {key: 'gifted', label: 'Gifted', width: 200, align: 'right'},
  {key: 'usage', label: 'Usage', width: 200, align: 'right'},
] as const;

const PAGE_SIZE = 10;

export function CustomerHistory({orgId, hasMigratedToBillingPlatform, ...props}: Props) {
  if (hasMigratedToBillingPlatform) {
    return <ReceiptHistory orgId={orgId} inPanel={props.inPanel} />;
  }
  return (
    <ResultGrid
      path={`/_admin/customers/${orgId}/`}
      endpoint={`/customers/${orgId}/history/`}
      method="GET"
      defaultParams={{per_page: PAGE_SIZE}}
      useQueryString={false}
      columns={[...COLUMNS]}
      columnsForRow={historyRowCells}
      {...props}
    />
  );
}

/**
 * The cells of a period in the shape of `/history/`: a legacy period, or the open
 * contract from `/history/current/`.
 */
function historyRowCells(row: BillingHistory) {
  const sortedCategories = sortCategories(row.categories);
  const reservedBudgets = row.reservedBudgets ?? [];
  const reservedBudgetMetricHistories: Record<string, ReservedBudgetMetricHistory> = {};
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
        {row.plan} — {row.planName}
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
        {row.onDemandMaxSpend === -1 ? 'unlimited' : formatCurrency(row.onDemandMaxSpend)}
      </Text>
    </Table.RowCell>,
    <Table.RowCell key="reserved" justify="end">
      <Stack gap="xs" align="end">
        {sortedCategories
          .filter(({reserved}) => reserved !== RESERVED_BUDGET_QUOTA)
          .map(({category, reserved}) => (
            <div key={category}>
              {formatReservedWithUnits(reserved, category)}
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
              {getPlanCategoryName({plan: row.planDetails, category, ...displayOptions})}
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
}

const TABLE_COLUMNS: TableColumnConfig[] = COLUMNS.map(column => ({
  key: column.key,
  width:
    'width' in column ? 'minmax(min-content, max-content)' : 'minmax(min-content, auto)',
}));

/**
 * The periods of an org on the billing platform. Legacy invoicing stops at the
 * period the org migrated in, so the list comes from what billed each period:
 * the open contract from `/history/current/`, then each receipt that bills
 * usage, newest first, with its period and usage from the receipt's usage
 * endpoint. The receipts list pages the rows below the open period.
 */
function ReceiptHistory({inPanel, orgId}: {inPanel: Props['inPanel']; orgId: string}) {
  const [cursor, setCursor] = useState<string | undefined>(undefined);
  const current = useQuery(
    apiOptions.as<BillingHistory>()('/customers/$organizationIdOrSlug/history/current/', {
      path: {organizationIdOrSlug: orgId},
      staleTime: 0,
    })
  );
  const receipts = useQuery({
    ...apiOptions.as<InvoiceBase[]>()('/customers/$organizationIdOrSlug/invoices/', {
      path: {organizationIdOrSlug: orgId},
      query: {per_page: PAGE_SIZE, cursor},
      staleTime: 0,
    }),
    select: selectJsonWithHeaders,
  });

  // A receipt without usage links billed no period's usage, such as a
  // mid-period charge.
  const billedReceipts = receipts.data?.json.filter(invoice => invoice.usageCsvLinks);
  // The open period sits above the first page only. Staff can mark an org
  // migrated before it has a contract, and then there is no open period.
  const openPeriod = cursor === undefined ? current.data : undefined;

  let body: React.ReactNode;
  if (receipts.isPending) {
    body = (
      <Table.Empty>
        <LoadingIndicator />
      </Table.Empty>
    );
  } else if (receipts.isError) {
    body = (
      <Table.Empty>
        <LoadingError onRetry={receipts.refetch} />
      </Table.Empty>
    );
  } else if (!openPeriod && !billedReceipts?.length) {
    body = <Table.Empty>No results</Table.Empty>;
  } else {
    body = (
      <Fragment>
        {openPeriod && <TopAlignedRow>{historyRowCells(openPeriod)}</TopAlignedRow>}
        {billedReceipts?.map(invoice => (
          <ReceiptRow
            key={invoice.id}
            orgId={orgId}
            invoice={invoice}
            plan={current.data?.planDetails}
          />
        ))}
      </Fragment>
    );
  }

  const table = (
    <PanelBodyTable
      aria-label="Usage"
      columns={TABLE_COLUMNS}
      scrollable
      header={
        <Table.HeaderRow>
          {COLUMNS.map(column => (
            <Table.HeaderCell
              key={column.key}
              align={'align' in column ? column.align : undefined}
              style={'width' in column ? {minWidth: column.width} : undefined}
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
  const pageLinks = receipts.data?.headers.Link;

  return (
    <Fragment>
      {CustomPanel && CustomPanel !== true ? (
        <CustomPanel>{table}</CustomPanel>
      ) : (
        <Panel>{table}</Panel>
      )}
      {pageLinks && (
        <Container marginBottom="2xl">
          <Pagination
            {...getPaginationProps(pageLinks)}
            onCursor={nextCursor => setCursor(nextCursor)}
          />
        </Container>
      )}
    </Fragment>
  );
}

/**
 * A billed period from its receipt: the period and the accepted usage of each
 * category of the receipt's usage CSV. The usage endpoint has no reserved,
 * gifted or pay-as-you-go figures, so those cells show a dash.
 */
function ReceiptRow({
  invoice,
  orgId,
  plan,
}: {
  invoice: InvoiceBase;
  orgId: string;
  plan: Plan | undefined;
}) {
  const {data, isPending} = useQuery(
    apiOptions.as<InvoiceUsage>()(
      '/customers/$organizationIdOrSlug/invoices/$invoiceId/usage/',
      {
        path: {organizationIdOrSlug: orgId, invoiceId: invoice.id},
        // The usage of a billed period does not change.
        staleTime: 'static',
      }
    )
  );
  const notInEndpoint = <Text variant="muted">—</Text>;

  return (
    <TopAlignedRow>
      <Table.RowCell direction="column" align="start" gap="xs">
        {data
          ? `${moment(data.periodStart).format('ll')} › ${moment(data.periodEnd).format('ll')}`
          : '—'}
        <Text size="xs">Receipt of {moment(invoice.dateCreated).format('ll')}</Text>
      </Table.RowCell>
      <Table.RowCell justify="end">{notInEndpoint}</Table.RowCell>
      <Table.RowCell justify="end">{notInEndpoint}</Table.RowCell>
      <Table.RowCell justify="end">{notInEndpoint}</Table.RowCell>
      <Table.RowCell justify="end">
        {isPending ? (
          <LoadingIndicator mini />
        ) : (
          <Stack gap="xs" align="end">
            {data?.categories.map(category => (
              <div key={category.category}>
                {formatUsageWithUnits(category.usage, category.category as DataCategory, {
                  useUnitScaling: true,
                })}
                <Container as="span" marginLeft="xs">
                  {categoryName(category, plan)}
                </Container>
              </div>
            ))}
          </Stack>
        )}
      </Table.RowCell>
    </TopAlignedRow>
  );
}

/**
 * The name the other rows use for a data category, in the open period's plan. A line item with no data
 * category, such as a seat, keeps the label of its usage CSV column.
 */
function categoryName(
  {category, label}: InvoiceUsage['categories'][number],
  plan: Plan | undefined
) {
  return Object.values(DataCategory).includes(category as DataCategory)
    ? getPlanCategoryName({plan, category: category as DataCategory, capitalize: false})
    : label;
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
