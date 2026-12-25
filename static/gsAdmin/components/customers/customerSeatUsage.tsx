import {useQuery} from '@tanstack/react-query';
import moment from 'moment-timezone';

import {Flex, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {BarChart} from 'sentry/components/charts/barChart';
import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {DATA_CATEGORY_INFO} from 'sentry/constants';
import type {Organization} from 'sentry/types/organization';
import {apiOptions} from 'sentry/utils/api/apiOptions';

import {useCustomerStatsDatetime} from 'admin/components/customers/customerStats';

type SeatUsageGroup = {
  by: {category: string};
  series: {seats: number[]};
  totals: {seats: number};
};

type SeatUsage = {
  end: string;
  groups: SeatUsageGroup[];
  intervals: string[];
  start: string;
};

type Props = {
  orgSlug: Organization['slug'];
  onDemandPeriodEnd?: string;
  onDemandPeriodStart?: string;
};

function getCategoryTitle(category: string): string {
  return (
    Object.values(DATA_CATEGORY_INFO).find(info => info.plural === category)?.titleName ??
    category
  );
}

/**
 * Charts the seats that became billable on each day, from the usage service.
 */
export function CustomerSeatUsage({
  orgSlug,
  onDemandPeriodStart,
  onDemandPeriodEnd,
}: Props) {
  // The on-demand period names its last day, and the endpoint takes an
  // exclusive end, so ask for the day after to include that last day.
  const dataDatetime = useCustomerStatsDatetime(
    onDemandPeriodStart,
    onDemandPeriodEnd
      ? moment.utc(onDemandPeriodEnd).add(1, 'day').format('YYYY-MM-DD')
      : undefined
  );

  const {
    isPending,
    isError,
    data: seatUsage,
    refetch,
  } = useQuery({
    ...apiOptions.as<SeatUsage>()('/_admin/customers/$organizationIdOrSlug/seat-usage/', {
      path: {organizationIdOrSlug: orgSlug},
      query: {
        start: dataDatetime.start,
        end: dataDatetime.end,
        statsPeriod: dataDatetime.period,
      },
      staleTime: Infinity,
    }),
    retry: false,
  });

  if (isPending) {
    return <LoadingIndicator />;
  }

  if (isError) {
    return <LoadingError onRetry={refetch} />;
  }

  const series = seatUsage.groups.map(group => ({
    seriesName: getCategoryTitle(group.by.category),
    data: seatUsage.intervals.map((day, index) => ({
      name: day,
      value: group.series.seats[index] ?? 0,
    })),
  }));

  return (
    <Stack gap="xl">
      <BarChart
        stacked
        isGroupedByDate
        utc
        animation={false}
        series={series}
        grid={{left: 0, right: 0}}
        yAxis={{minInterval: 1}}
      />
      <Flex gap="3xl" wrap="wrap">
        {seatUsage.groups.map(group => (
          <Flex key={group.by.category} gap="xs">
            <Text bold>{getCategoryTitle(group.by.category)}</Text>
            <Text>{group.totals.seats.toLocaleString()}</Text>
          </Flex>
        ))}
      </Flex>
    </Stack>
  );
}
