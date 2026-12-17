import {Fragment, useState} from 'react';
import styled from '@emotion/styled';
import {IconChevron} from '@sentry/icons/chevron';
import {IconDownload} from '@sentry/icons/download';
import {useQuery} from '@tanstack/react-query';
import moment from 'moment-timezone';
import {useQueryState} from 'nuqs';

import {Badge} from '@sentry/scraps/badge';
import {Button} from '@sentry/scraps/button';
import {CompactSelect, type SelectOption} from '@sentry/scraps/compactSelect';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {Pagination} from '@sentry/scraps/pagination';
import {Text} from '@sentry/scraps/text';

import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {PanelItem} from 'sentry/components/panels/panelItem';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {t, tct} from 'sentry/locale';
import {DataCategory} from 'sentry/types/core';
import {apiOptions, selectJsonWithHeaders} from 'sentry/utils/api/apiOptions';
import {formatPercentage} from 'sentry/utils/number/formatPercentage';
import {getPaginationProps} from 'sentry/utils/pagination';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useProjects} from 'sentry/utils/useProjects';
import {SettingsPageHeader} from 'sentry/views/settings/components/settingsPageHeader';

import {SubscriptionLoadingFallback} from 'getsentry/components/subscriptionLoadingFallback';
import {RESERVED_BUDGET_QUOTA, UNLIMITED, UNLIMITED_ONDEMAND} from 'getsentry/constants';
import {useSubscription} from 'getsentry/hooks/useSubscription';
import type {
  BillingHistory,
  BillingMetricHistory,
  Plan,
  Subscription,
} from 'getsentry/types';
import {OnDemandBudgetMode} from 'getsentry/types';
import {
  convertUsageToReservedUnit,
  displayBudgetName,
  displayPriceWithCents,
  formatReservedWithUnits,
  formatUsageWithUnits,
  getSoftCapType,
} from 'getsentry/utils/billing';
import {getPlanCategoryName, sortCategories} from 'getsentry/utils/dataCategory';
import {receiptAsHistory, type ReceiptWithUsage} from 'getsentry/utils/receiptUsage';
import {trackGetsentryAnalytics} from 'getsentry/utils/trackGetsentryAnalytics';
import {ContactBillingMembers} from 'getsentry/views/contactBillingMembers';
import {SubscriptionPageContainer} from 'getsentry/views/subscriptionPage/components/subscriptionPageContainer';

import {StripedTable} from './styles';

function usagePercentage(usage: number, prepaid: number | null): string {
  if (prepaid === null || prepaid === 0) {
    return t('0%');
  }
  if (usage > prepaid) {
    return '>100%';
  }
  return formatPercentage(usage / prepaid, 0);
}

type DisplayProps = {
  metricHistory: BillingMetricHistory;
  hadCustomDynamicSampling?: boolean;
  plan?: Plan;
};

function getCategoryDisplay({
  plan,
  metricHistory,
  hadCustomDynamicSampling,
}: DisplayProps): React.ReactNode {
  const displayName = getPlanCategoryName({
    plan,
    category: metricHistory.category,
    hadCustomDynamicSampling,
  });
  const softCapName = getSoftCapType(metricHistory);
  return softCapName
    ? tct('[displayName] ([softCapName])', {displayName, softCapName})
    : displayName;
}

const PAGE_SIZE = 10;

/**
 * An org's periods, legacy or migrated, from what billed each one: the open
 * period from `/history/current/`, then each receipt that bills usage, newest
 * first, with its usage table. Each page of receipts is one request; the open
 * period sits above the first.
 */
export default function UsageHistory() {
  const organization = useOrganization();
  const subscription = useSubscription();
  const [cursor] = useQueryState('cursor');

  const current = useQuery(
    apiOptions.as<BillingHistory>()('/customers/$organizationIdOrSlug/history/current/', {
      path: {organizationIdOrSlug: organization.slug},
      staleTime: 0,
    })
  );
  const {data, isPending, isError, refetch} = useQuery({
    ...apiOptions.as<ReceiptWithUsage[]>()('/customers/$organizationIdOrSlug/invoices/', {
      path: {organizationIdOrSlug: organization.slug},
      query: {per_page: PAGE_SIZE, cursor: cursor ?? undefined, usage: '1'},
      staleTime: 0,
    }),
    select: selectJsonWithHeaders,
  });

  const usageListPageLinks = data?.headers.Link;
  const hasBillingPerms = organization.access?.includes('org:billing');
  // Previous leads back to the first page with a cursor, so the list's links
  // tell: the first page has no previous page.
  const isFirstPage =
    !cursor || getPaginationProps(usageListPageLinks).previous?.disabled === true;
  const rows: BillingHistory[] = [
    ...(isFirstPage && current.data ? [current.data] : []),
    // A receipt without its table comes from a receipts list that does not know
    // ?usage=1; it is left out rather than shown empty.
    ...(data?.json ?? [])
      .filter(receipt => receipt.usage)
      .map(receipt => ({
        ...receiptAsHistory(receipt),
        // Name the categories as the open period's plan does.
        planDetails: current.data?.planDetails,
      })),
  ];

  if (!subscription) {
    return <SubscriptionLoadingFallback />;
  }

  return (
    <SubscriptionPageContainer>
      <SentryDocumentTitle title={t('Usage History')} orgSlug={organization.slug} />
      <SettingsPageHeader title={t('Usage History')} />
      {isPending ? (
        <LoadingIndicator />
      ) : isError ? (
        <LoadingError onRetry={refetch} />
      ) : hasBillingPerms ? (
        <Fragment>
          <Container background="primary" borderColor="primary" radius="md">
            {rows.map(row => (
              <UsageHistoryRow
                // The open period's id and a receipt's come from separate sequences.
                key={row.isCurrent ? `current-${row.id}` : `receipt-${row.id}`}
                history={row}
                subscription={subscription}
              />
            ))}
          </Container>
          {usageListPageLinks && (
            <Pagination {...getPaginationProps(usageListPageLinks)} />
          )}
        </Fragment>
      ) : (
        <ContactBillingMembers />
      )}
    </SubscriptionPageContainer>
  );
}

type RowProps = {history: BillingHistory; subscription: Subscription};

function OnDemandUsage({
  history,
  sortedCategories,
}: {
  history: BillingHistory;
  sortedCategories: BillingMetricHistory[];
}) {
  if (!history.onDemandMaxSpend) {
    return null;
  }

  const ondemandUsageItems = sortedCategories.map(metricHistory => {
    const onDemandBudget =
      history.onDemandBudgetMode === OnDemandBudgetMode.SHARED
        ? history.onDemandMaxSpend
        : metricHistory.onDemandBudget;

    return (
      <tr key={`ondemand-${metricHistory.category}`}>
        <td>{getCategoryDisplay({plan: history.planDetails, metricHistory})}</td>
        <td>{displayPriceWithCents({cents: metricHistory.onDemandSpendUsed})}</td>
        <td>
          {history.onDemandMaxSpend === UNLIMITED_ONDEMAND
            ? UNLIMITED
            : history.onDemandBudgetMode === OnDemandBudgetMode.SHARED
              ? '\u2014'
              : displayPriceWithCents({cents: onDemandBudget})}
        </td>
        <td>
          {history.onDemandMaxSpend === UNLIMITED_ONDEMAND || onDemandBudget === 0
            ? '0%'
            : formatPercentage(metricHistory.onDemandSpendUsed / onDemandBudget, 0)}
        </td>
      </tr>
    );
  });

  return (
    <HistoryTable>
      <thead>
        <tr>
          <th>
            {tct('[budgetTerm] Spend[suffix]', {
              budgetTerm: displayBudgetName(history.planDetails, {title: true}),
              suffix: history.planDetails?.hasOnDemandModes
                ? history.onDemandBudgetMode === OnDemandBudgetMode.PER_CATEGORY
                  ? ' (Per-Category)'
                  : ' (Shared)'
                : '',
            })}
          </th>
          <th>{t('Amount Spent')}</th>
          <th>{t('Maximum')}</th>
          <th>{t('Used (%)')}</th>
        </tr>
      </thead>
      <tbody>
        {ondemandUsageItems}
        <tr>
          <td>{t('Total')}</td>
          <td>{displayPriceWithCents({cents: history.onDemandSpend})}</td>
          <td>
            {history.onDemandMaxSpend === UNLIMITED_ONDEMAND
              ? UNLIMITED
              : displayPriceWithCents({cents: history.onDemandMaxSpend})}
          </td>
          <td>
            {history.onDemandMaxSpend === UNLIMITED_ONDEMAND
              ? '0%'
              : formatPercentage(history.onDemandSpend / history.onDemandMaxSpend, 0)}
          </td>
        </tr>
      </tbody>
    </HistoryTable>
  );
}

function UsageHistoryRow({history}: RowProps) {
  const organization = useOrganization();
  const [expanded, setExpanded] = useState(history.isCurrent);
  const {projects, onSearch: onProjectSearch} = useProjects();

  const {categories} = history;

  // Only display categories with billing metric history
  const sortedCategories = sortCategories(categories);

  const hasGifts = Object.values(DataCategory).some(c => {
    return !!categories[c]?.free;
  });

  return (
    <StyledPanelItem>
      <Flex
        justify={{zero: 'start', '3xl': 'between'}}
        direction={{zero: 'column', '3xl': 'row'}}
        gap="xl"
      >
        <Flex gap="lg">
          <Button
            data-test-id="history-expand"
            size="sm"
            onClick={() => setExpanded(!expanded)}
            icon={<IconChevron direction={expanded ? 'up' : 'down'} />}
            aria-label={t('Expand history')}
          />
          <Stack gap="sm">
            <Flex gap="sm" align="center">
              <Text variant="muted">
                {moment(history.periodStart).format('ll')} -{' '}
                {moment(history.periodEnd).format('ll')}
              </Text>
              {history.isCurrent && <Badge variant="muted">{t('Current')}</Badge>}
            </Flex>
            <Text bold>{tct('[planName] Plan', {planName: history.planName})}</Text>
          </Stack>
        </Flex>
        <Flex align="center" gap="md" wrap="wrap">
          <Button
            icon={<IconDownload />}
            onClick={() => {
              trackGetsentryAnalytics('subscription_page.download_reports.clicked', {
                organization,
                reportType: 'summary',
              });
              window.open(history.links.csv, '_blank');
            }}
          >
            {t('Download Summary')}
          </Button>
          <CompactSelect
            trigger={triggerProps => (
              <OverlayTrigger.Button {...triggerProps} icon={<IconDownload />}>
                {t('Download Project Breakdown')}
              </OverlayTrigger.Button>
            )}
            search={{placeholder: t('Filter projects'), onChange: onProjectSearch}}
            options={projects.map(project => ({
              value: project.slug,
              label: project.slug,
              textValue: project.slug,
            }))}
            value={undefined}
            onChange={(option: SelectOption<string>) => {
              trackGetsentryAnalytics('subscription_page.download_reports.clicked', {
                organization,
                reportType: 'project_breakdown',
              });
              window.open(`${history.links.csvPerProject}${option.value}/`, '_blank');
            }}
          />
        </Flex>
      </Flex>
      {expanded && (
        <Container padding="xl 0">
          <HistoryTable key="usage">
            <thead>
              <tr>
                <th>{t('Type')}</th>
                <th>{t('Accepted')}</th>
                <th>{t('Reserved')}</th>
                {hasGifts && <th>{t('Gifted')}</th>}
                <th>{t('Used (%)')}</th>
              </tr>
            </thead>
            <tbody>
              {sortedCategories
                .filter(
                  metricHistory =>
                    metricHistory.category !== DataCategory.SPANS_INDEXED ||
                    (metricHistory.category === DataCategory.SPANS_INDEXED &&
                      history.hadCustomDynamicSampling)
                )
                .map(metricHistory => (
                  <tr key={metricHistory.category}>
                    <td>
                      {getCategoryDisplay({
                        plan: history.planDetails,
                        metricHistory,
                        hadCustomDynamicSampling: history.hadCustomDynamicSampling,
                      })}
                    </td>
                    <td>
                      {formatUsageWithUnits(metricHistory.usage, metricHistory.category, {
                        useUnitScaling:
                          metricHistory.category === DataCategory.ATTACHMENTS,
                      })}
                    </td>
                    <td>
                      {formatReservedWithUnits(
                        metricHistory.reserved,
                        metricHistory.category
                      )}
                    </td>
                    {hasGifts && (
                      <td>
                        {formatReservedWithUnits(
                          metricHistory.free,
                          metricHistory.category,
                          {isGifted: true}
                        )}
                      </td>
                    )}
                    <td>
                      {metricHistory.reserved === RESERVED_BUDGET_QUOTA
                        ? 'N/A'
                        : usagePercentage(
                            convertUsageToReservedUnit(
                              metricHistory.usage,
                              metricHistory.category
                            ),
                            metricHistory.prepaid
                          )}
                    </td>
                  </tr>
                ))}
            </tbody>
          </HistoryTable>
          <OnDemandUsage history={history} sortedCategories={sortedCategories} />
        </Container>
      )}
    </StyledPanelItem>
  );
}

const StyledPanelItem = styled(PanelItem)`
  flex-direction: column;
`;

const HistoryTable = styled(StripedTable)`
  table-layout: fixed;

  th,
  td {
    padding: ${p => p.theme.space.md};
    text-align: right;
  }
  th:first-child,
  td:first-child {
    text-align: left;
  }
  th:first-child {
    padding-left: 0;
  }
`;
