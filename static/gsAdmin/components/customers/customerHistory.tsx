import {useQuery} from '@tanstack/react-query';
import moment from 'moment-timezone';

import {Stack, Container} from '@sentry/scraps/layout';
import {Table} from '@sentry/scraps/table';
import {Text} from '@sentry/scraps/text';

import {ResultGrid} from 'sentry/components/resultGrid';
import {DataCategory} from 'sentry/types/core';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {oxfordizeArray} from 'sentry/utils/oxfordizeArray';
import {parseLinkHeader} from 'sentry/utils/parseLinkHeader';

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

type Props = Partial<React.ComponentProps<typeof ResultGrid>> & {orgId: string};

/**
 * The periods of an org, legacy or migrated, from what billed each period: the
 * open period from `/history/current/`, then each receipt that bills usage,
 * newest first, with its usage table. Legacy invoicing stops at the period an
 * org migrates in, and the receipts list both systems' invoices.
 */
export function CustomerHistory({orgId, ...props}: Props) {
  const current = useQuery(
    apiOptions.as<BillingHistory>()('/customers/$organizationIdOrSlug/history/current/', {
      path: {organizationIdOrSlug: orgId},
      staleTime: 0,
    })
  );
  return (
    <ResultGrid
      path={`/_admin/customers/${orgId}/`}
      endpoint={`/customers/${orgId}/invoices/`}
      method="GET"
      defaultParams={{per_page: 10, usage: '1'}}
      useQueryString={false}
      // null holds the open period's place above each page of receipts.
      rowsFromData={(receipts: ReceiptWithUsage[]) => [null, ...receipts]}
      keyForRow={(receipt: ReceiptWithUsage | null) => receipt?.id ?? 'open-period'}
      columns={[
        {key: 'period', label: 'Period'},
        {key: 'onDemand', label: 'Pay-as-you-go', width: 200, align: 'right'},
        {key: 'reserved', label: 'Reserved', width: 200, align: 'right'},
        {key: 'gifted', label: 'Gifted', width: 200, align: 'right'},
        {key: 'usage', label: 'Usage', width: 200, align: 'right'},
      ]}
      columnsForRow={(receipt: ReceiptWithUsage | null, _rows, {cursor, pageLinks}) => {
        // The open period sits above the first page only. Previous goes back to
        // it with a cursor, so the links tell: the first page has no previous
        // page. An org migrated before it has a contract has no open period.
        const firstPage =
          !cursor || parseLinkHeader(pageLinks).previous?.results === false;
        const row = receipt
          ? // Name the categories as the open period's plan does.
            {...receiptAsHistory(receipt), planDetails: current.data?.planDetails}
          : // A contract's plan id is its package's, which means nothing here.
            firstPage && current.data && {...current.data, plan: ''};
        if (!row) {
          return [];
        }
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
      {...props}
    />
  );
}
