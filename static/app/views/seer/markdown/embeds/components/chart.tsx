import {useTheme, type Theme} from '@emotion/react';

import {Container, Stack} from '@sentry/scraps/layout';
import {Heading, Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';
import {escape} from 'sentry/utils';
import {DurationUnit, SizeUnit} from 'sentry/utils/discover/fields';
import {DisplayType} from 'sentry/views/dashboards/types';
import {CategoricalSeriesWidgetVisualization} from 'sentry/views/dashboards/widgets/categoricalSeriesWidget/categoricalSeriesWidgetVisualization';
import {Bars as CategoricalBars} from 'sentry/views/dashboards/widgets/categoricalSeriesWidget/plottables/bars';
import type {
  CategoricalSeries,
  TimeSeries,
} from 'sentry/views/dashboards/widgets/common/types';
import {createPlottableFromTimeSeries} from 'sentry/views/dashboards/widgets/timeSeriesWidget/plottables/createPlottableFromTimeSeries';
import type {Plottable} from 'sentry/views/dashboards/widgets/timeSeriesWidget/plottables/plottable';
import {TimeSeriesWidgetVisualization} from 'sentry/views/dashboards/widgets/timeSeriesWidget/timeSeriesWidgetVisualization';
import {defineSeerEmbed, type EmbedOutput} from 'sentry/views/seer/markdown/embeds/utils';

import type {ChartUnit} from './chartTypes';
import {SeerEmbedBlock} from './seerEmbedBlock';

type TimeSeriesVisualization = 'line' | 'area' | 'bar';

const UNIT_METADATA = {
  number: {valueType: 'number', valueUnit: null},
  percentage: {valueType: 'percentage', valueUnit: null},
  duration: {valueType: 'duration', valueUnit: DurationUnit.MILLISECOND},
  bytes: {valueType: 'size', valueUnit: SizeUnit.BYTE},
} satisfies Record<ChartUnit, Pick<TimeSeries['meta'], 'valueType' | 'valueUnit'>>;

const DISPLAY_TYPES = {
  line: DisplayType.LINE,
  area: DisplayType.AREA,
  bar: DisplayType.BAR,
} satisfies Record<TimeSeriesVisualization, DisplayType>;

// The agent often copies offset-less times out of Sentry URLs, which Sentry reads
// as UTC. `Date.parse` would read them as the viewer's local time instead.
function parseTimestamp(x: string | number): number {
  const value = String(x);
  return Date.parse(/(Z|[+-]\d{2}(:?\d{2})?)$/i.test(value) ? value : `${value}Z`);
}

function getInterval(timestamps: number[]): number {
  const intervals = timestamps
    .slice(1)
    .map((timestamp, index) => timestamp - timestamps[index]!)
    .filter(interval => interval > 0);
  return intervals.length > 0 ? Math.min(...intervals) : 0;
}

function normalizeValue(value: number | null, unit: ChartUnit): number | null {
  if (value === null) {
    return null;
  }
  return unit === 'percentage' ? value / 100 : value;
}

function getSeriesLabel(series: {label: string} | {name: string}): string {
  return 'label' in series ? series.label : series.name;
}

type ChartPoint = EmbedOutput<'chart'>['series'][number]['data'][number];

function describeTransformation(point: ChartPoint): string | null {
  if (point.filled && point.smoothed) {
    return t('filled and smoothed');
  }
  if (point.filled) {
    return t('filled');
  }
  if (point.smoothed) {
    return t('smoothed');
  }
  return null;
}

/**
 * The chart draws filled and smoothed values like any other, as charts do
 * elsewhere in Sentry. The tooltip says which values a transformation produced,
 * the same way it flags incomplete buckets.
 */
function getTransformationTooltipDetails(
  series: EmbedOutput<'chart'>['series'],
  theme: Theme
): ((seriesNames: string[], timestamp: number) => string) | undefined {
  const notesBySeries = new Map(
    series.map((item, index) => [
      `seer-chart-series-${index}`,
      new Map(
        item.data.flatMap(point => {
          const transformation = describeTransformation(point);
          return transformation === null
            ? []
            : [
                [
                  parseTimestamp(point.x),
                  t('%s: %s value', getSeriesLabel(item), transformation),
                ] as const,
              ];
        })
      ),
    ])
  );
  if ([...notesBySeries.values()].every(notes => notes.size === 0)) {
    return undefined;
  }

  const style = [
    `border-top: solid 1px ${theme.tokens.border.secondary}`,
    `margin: ${theme.space.md} calc(-1 * ${theme.space.xl}) 0`,
    `padding: ${theme.space.md} ${theme.space.xl} 0`,
    `color: ${theme.tokens.content.secondary}`,
  ].join('; ');

  return (seriesNames, timestamp) => {
    const lines = seriesNames.flatMap(name => {
      const note = notesBySeries.get(name)?.get(timestamp);
      return note ? [`<div>${escape(note)}</div>`] : [];
    });
    // `.tooltip-series > div` is a flex row, so nest the lines to stack them.
    return lines.length > 0
      ? `<div style="${style}"><div>${lines.join('')}</div></div>`
      : '';
  };
}

export function ChartContent({
  data: {title, subtitle, visualization, x_axis: xAxis, y_axis_unit: yAxisUnit, series},
  showHeader = true,
}: {
  data: EmbedOutput<'chart'>;
  showHeader?: boolean;
}) {
  const theme = useTheme();
  const metadata = UNIT_METADATA[yAxisUnit];

  // Both visualizations throw when nothing is plottable, so a chart of only
  // missing values shows the same empty state as a dashboard widget.
  const hasValues = series.some(item => item.data.some(point => point.y !== null));

  // The categorical visualization only draws bars, so a category line or area
  // chart falls back to bars rather than dropping the agent's data.
  const visualizationComponent = hasValues ? (
    xAxis === 'category' ? (
      <CategoricalSeriesWidgetVisualization
        plottables={series.map((item, index) => {
          const categoricalSeries: CategoricalSeries = {
            valueAxis: `seer-chart-series-${index}`,
            meta: metadata,
            values: item.data.map(point => ({
              category: point.x,
              value: normalizeValue(point.y, yAxisUnit),
            })),
          };
          return new CategoricalBars(categoricalSeries, {alias: getSeriesLabel(item)});
        })}
      />
    ) : (
      <TimeSeriesWidgetVisualization
        onZoom={() => {}}
        pageFilters={{
          datetime: {
            start: new Date(
              Math.min(
                ...series.flatMap(item => item.data.map(point => parseTimestamp(point.x)))
              )
            ).toISOString(),
            end: new Date(
              Math.max(
                ...series.flatMap(item => item.data.map(point => parseTimestamp(point.x)))
              )
            ).toISOString(),
            period: null,
            // Draw in the viewer's timezone, like the rest of Sentry's charts.
            utc: false,
          },
          environments: [],
          projects: [],
        }}
        plottables={series
          .map((item, index) => {
            const values = item.data
              .map(point => ({
                timestamp: parseTimestamp(point.x),
                value: normalizeValue(point.y, yAxisUnit),
              }))
              .toSorted((left, right) => left.timestamp - right.timestamp);
            const timeSeries: TimeSeries = {
              yAxis: `seer-chart-series-${index}`,
              meta: {
                ...metadata,
                interval: getInterval(values.map(point => point.timestamp)),
              },
              values,
            };
            return createPlottableFromTimeSeries(
              DISPLAY_TYPES[visualization],
              timeSeries,
              {alias: getSeriesLabel(item), name: `seer-chart-series-${index}`}
            );
          })
          .filter((plottable): plottable is Plottable => plottable !== null)}
        renderTooltipSeriesDetails={getTransformationTooltipDetails(series, theme)}
        showReleaseAs="none"
        // An embed's chart is as wide as the card it sits in, which is narrow
        // and clips. Left to size itself to a model-written series name, the
        // legend's "+n more" menu grows past the card and is cut off.
        truncateLegendMenuLabels
      />
    )
  ) : (
    <TimeSeriesWidgetVisualization.NoData />
  );

  return (
    <Stack gap="0" width="100%">
      {showHeader ? (
        <Stack gap="2xs" paddingBottom="sm">
          <Heading as="h3" size="md">
            {title}
          </Heading>
          {subtitle ? (
            <Text size="sm" variant="muted">
              {subtitle}
            </Text>
          ) : null}
        </Stack>
      ) : null}
      {/*
        Inline-size containment: without it a wide legend sets this box's
        min-content width, which no ancestor can shrink below, and the chart
        overflows its container. Containment computes the width as if the box
        were empty, so the legend measures against the container instead of
        dictating it.
      */}
      <Container
        containerType="inline-size"
        data-test-id="seer-chart-content"
        height="220px"
        width="100%"
      >
        {visualizationComponent}
      </Container>
    </Stack>
  );
}

export const Chart = defineSeerEmbed({
  name: 'chart',
  render(data, level) {
    switch (level) {
      case 'markdown':
        // A plot has no text form; the heading names the data being cited.
        return data.subtitle ? `${data.title}: ${data.subtitle}` : data.title;
      case 'block':
      case 'inline':
        return (
          // No link out: the chart is drawn from data in the answer, so there
          // is no page in Sentry showing the same thing. The card's header band
          // takes the chart's title -- it has no second line for the subtitle,
          // which moves into the panel above the plot.
          // Left expanded, the card's default: a chart is the point of the
          // sentence that introduces it.
          <SeerEmbedBlock gap="sm" testId="seer-chart-embed" title={data.title}>
            {data.subtitle ? (
              <Text size="sm" variant="muted">
                {data.subtitle}
              </Text>
            ) : null}
            <ChartContent data={data} showHeader={false} />
          </SeerEmbedBlock>
        );
    }
  },
});
