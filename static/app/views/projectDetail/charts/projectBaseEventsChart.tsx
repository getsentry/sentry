import {useEffect, useEffectEvent} from 'react';
import {useQuery} from '@tanstack/react-query';

import {InfoTip} from '@sentry/scraps/info';

import {eventsMetaApiOptions} from 'sentry/actionCreators/events';
import type {EventsChartProps} from 'sentry/components/charts/eventsChart';
import {EventsChart} from 'sentry/components/charts/eventsChart';
import {HeaderTitleLegend} from 'sentry/components/charts/styles';
import {normalizeDateTimeParams} from 'sentry/components/pageFilters/parse';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {t} from 'sentry/locale';
import type {PageFilters, PageFilterDatetime} from 'sentry/types/core';
import {axisLabelFormatter} from 'sentry/utils/discover/charts';
import {aggregateOutputType} from 'sentry/utils/discover/fields';
import {DiscoverDatasets} from 'sentry/utils/discover/types';
import {getDynamicText} from 'sentry/utils/getDynamicText';

type Props = Omit<
  EventsChartProps,
  keyof Omit<PageFilters, 'datetime'> | keyof PageFilterDatetime
> & {
  onTotalValuesChange: (value: number | null) => void;
  title: string;
  yAxis: string;
  help?: string;
};

export function ProjectBaseEventsChart({
  location,
  organization,
  api,
  yAxis,
  query,
  field,
  title,
  help,
  onTotalValuesChange,
  dataset = DiscoverDatasets.SPANS,
  ...eventsChartProps
}: Props) {
  const {
    selection: {projects, environments, datetime},
  } = usePageFilters();
  const {start, end, period, utc} = datetime;

  const {data, isError} = useQuery(
    eventsMetaApiOptions({
      orgSlug: organization.slug,
      query: {
        field: [],
        query,
        dataset,
        environment: environments,
        project: projects.map(String),
        ...normalizeDateTimeParams(datetime),
      },
      staleTime: 0,
    })
  );

  // Report only when the result changes, not when the parent passes a new callback.
  const reportTotal = useEffectEvent((total: number | null) => {
    onTotalValuesChange(total);
  });

  useEffect(() => {
    if (isError) {
      reportTotal(null);
    } else if (data) {
      reportTotal(data.count);
    }
  }, [data, isError]);

  return getDynamicText({
    value: (
      <EventsChart
        {...eventsChartProps}
        location={location}
        organization={organization}
        showLegend
        yAxis={yAxis}
        query={query}
        api={api}
        projects={projects}
        dataset={dataset}
        environments={environments}
        start={start}
        end={end}
        period={period}
        utc={utc}
        field={field}
        currentSeriesName={t('This Period')}
        previousSeriesName={t('Previous Period')}
        disableableSeries={[t('This Period'), t('Previous Period')]}
        chartHeader={
          <HeaderTitleLegend>
            {title}
            {help && <InfoTip size="sm" position="top" title={help} />}
          </HeaderTitleLegend>
        }
        legendOptions={{right: 10, top: 0}}
        chartOptions={{
          grid: {left: '10px', right: '10px', top: '40px', bottom: '0px'},
          yAxis: {
            axisLabel: {
              formatter: (value: number) =>
                axisLabelFormatter(value, aggregateOutputType(yAxis)),
            },
            scale: true,
          },
        }}
      />
    ),
    fixed: `${title} Chart`,
  });
}
