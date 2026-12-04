import {useEffect, useEffectEvent} from 'react';
import * as Sentry from '@sentry/react';

import {InfoTip} from '@sentry/scraps/info';

import {fetchTotalCount} from 'sentry/actionCreators/events';
import type {EventsChartProps} from 'sentry/components/charts/eventsChart';
import {EventsChart} from 'sentry/components/charts/eventsChart';
import {HeaderTitleLegend} from 'sentry/components/charts/styles';
import {normalizeDateTimeParams} from 'sentry/components/pageFilters/parse';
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
  selection: PageFilters;
  title: string;
  yAxis: string;
  help?: string;
};

export function ProjectBaseEventsChart({
  location,
  organization,
  selection,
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
  const {projects, environments, datetime} = selection;
  const {start, end, period, utc} = datetime;

  // selectionKey is an argument so the effect below can depend on it without
  // the lint rule flagging it as an unnecessary dependency.
  const fetchTotals = useEffectEvent(
    async (_selectionKey: string, isCancelled: () => boolean) => {
      try {
        const totals = await fetchTotalCount(api, organization.slug, {
          field: [],
          query,
          dataset,
          environment: environments,
          project: projects.map(String),
          ...normalizeDateTimeParams(datetime),
        });
        if (!isCancelled()) {
          onTotalValuesChange(totals);
        }
      } catch (err) {
        if (!isCancelled()) {
          onTotalValuesChange(null);
        }
        Sentry.captureException(err);
      }
    }
  );

  // Re-fetch only when the non-utc values of the selection change.
  //
  // utc is not compared as there is a problem somewhere in the selection data
  // flow that results in it being undefined | null | boolean instead of
  // null | boolean. Dates are compared as strings because we aren't interested
  // in their identity.
  const selectionKey = JSON.stringify([
    projects,
    environments,
    period,
    start?.toString(),
    end?.toString(),
  ]);

  useEffect(() => {
    let cancelled = false;
    fetchTotals(selectionKey, () => cancelled);
    return () => {
      cancelled = true;
    };
  }, [selectionKey]);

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
