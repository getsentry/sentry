import {parseAsStringLiteral, useQueryState} from 'nuqs';

import {Container} from '@sentry/scraps/layout';

import {OptionSelector} from 'sentry/components/charts/optionSelector';
import {ChartControls, InlineContainer} from 'sentry/components/charts/styles';
import {t} from 'sentry/locale';
import {DataCategory} from 'sentry/types/core';
import {
  CHART_OPTIONS_DATA_TRANSFORM,
  ChartDataTransform,
} from 'sentry/views/organizationStats/usageChart';

import {checkIsAddOn} from 'getsentry/utils/billing';
import {getCategoryInfoFromPlural} from 'getsentry/utils/dataCategory';
import {trackGetsentryAnalytics} from 'getsentry/utils/trackGetsentryAnalytics';
import {ProductUsageChart} from 'getsentry/views/subscriptionPage/reservedUsageChart';
import type {BreakdownPanelProps} from 'getsentry/views/subscriptionPage/usageOverview/types';
import {UsageTotalsTable} from 'getsentry/views/subscriptionPage/usageTotalsTable';

const EMPTY_STAT_TOTAL = {
  accepted: 0,
  dropped: 0,
  droppedOther: 0,
  droppedOverQuota: 0,
  droppedSpikeProtection: 0,
  filtered: 0,
  projected: 0,
};

const transformParser = parseAsStringLiteral(
  Object.values(ChartDataTransform)
).withDefault(ChartDataTransform.CUMULATIVE);

export function UsageCharts({
  selectedProduct,
  usageData,
  subscription,
  organization,
}: BreakdownPanelProps) {
  const [transform, setTransform] = useQueryState('transform', transformParser);
  if (checkIsAddOn(selectedProduct)) {
    return null;
  }

  const category = selectedProduct as DataCategory;
  // we do not normalize metric history here because if it is isn't present
  // there shouldn't be any usage to show in charts anyway
  const metricHistory = subscription.categories[category];
  const categoryInfo = getCategoryInfoFromPlural(category);

  if (!metricHistory || !categoryInfo) {
    return null;
  }

  const {tallyType} = categoryInfo;
  if (tallyType === 'seat') {
    return null;
  }

  const {usage: billedUsage} = metricHistory;
  const stats = usageData.stats[category] ?? [];
  const totals = usageData.totals[category] ?? EMPTY_STAT_TOTAL;
  const usageStats = {[category]: stats};

  const footer = (
    <ChartControls>
      <InlineContainer>
        <OptionSelector
          title={t('Type')}
          selected={transform}
          options={CHART_OPTIONS_DATA_TRANSFORM}
          onChange={(val: string) => {
            trackGetsentryAnalytics(
              'subscription_page.usage_overview.transform_changed',
              {organization, subscription, transform: val}
            );
            setTransform(transformParser.parse(val), {history: 'push'});
          }}
        />
      </InlineContainer>
    </ChartControls>
  );

  return (
    <Container padding="xl">
      <ProductUsageChart
        usageStats={usageStats}
        subscription={subscription}
        category={category}
        transform={transform}
        usagePeriodStart={usageData.periodStart}
        usagePeriodEnd={usageData.periodEnd}
        footer={footer}
      />
      <UsageTotalsTable
        category={category}
        subscription={subscription}
        totals={{...totals, accepted: billedUsage}}
      />
    </Container>
  );
}
