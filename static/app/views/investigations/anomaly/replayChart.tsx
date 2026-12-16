import {formatDateTime} from '@sentry/scraps/dateTime';
import {Container, Flex} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';
import {useResolvedTheme} from '@sentry/scraps/theme';

import {BaseChart} from 'sentry/components/charts/baseChart';
import {markLine} from 'sentry/components/charts/components/markLine';
import {createLineSeries} from 'sentry/components/charts/series/lineSeries';
import {t} from 'sentry/locale';

import {formatValue, seriesName} from './format';
import type {Evaluation} from './types';

const RANGE_OPACITY = 0.25;
const CHANGE_OPACITY = 0.1;

export function ChartLegend({hasEpisode}: {hasEpisode: boolean}) {
  const theme = useResolvedTheme();
  const {neutral, bad} = theme.tokens.dataviz.semantic;
  const items = [
    {label: t('Actual'), style: {borderTop: `2px solid ${theme.tokens.content.accent}`}},
    {label: t('Expected'), style: {borderTop: `2px dashed ${neutral}`}},
    {
      label: t('Normal range'),
      style: {background: neutral, opacity: RANGE_OPACITY, height: 10},
    },
    ...(hasEpisode
      ? [
          {
            label: t('Replayed episode'),
            style: {background: bad, opacity: CHANGE_OPACITY, height: 10},
          },
        ]
      : []),
    {label: t('Detected'), style: {borderTop: `2px dashed ${bad}`}},
  ];

  return (
    <Flex gap="sm lg" wrap="wrap" align="center">
      {items.map(({label, style}) => (
        <Flex key={label} align="center" gap="xs">
          <Container aria-hidden width="16px" style={style} />
          <Text size="sm" variant="muted">
            {label}
          </Text>
        </Flex>
      ))}
    </Flex>
  );
}

export function ReplayChart({
  evaluation,
  detectedAt,
}: {
  detectedAt: string;
  evaluation: Evaluation;
}) {
  const theme = useResolvedTheme();
  const {neutral, bad} = theme.tokens.dataviz.semantic;
  const {minutes, displayStart, replayedTo, series} = evaluation;
  const start = Date.parse(displayStart);
  const end = Date.parse(replayedTo);
  const detected = Date.parse(detectedAt);
  const episodes: Array<[{xAxis: number}, {xAxis: number}]> = [];
  let openSince: number | null = null;
  let lowest = Infinity;
  let highest = -Infinity;
  let atDetection: Evaluation['minutes'][number] | undefined;

  const actual: Array<[number, number]> = [];
  const expected: Array<[number, number]> = [];
  const lower: Array<[number, number]> = [];
  const range: Array<[number, number]> = [];
  for (const minute of minutes) {
    const time = Date.parse(minute.timestamp);
    if (minute.episodeOpen) {
      openSince ??= time;
    } else if (openSince !== null) {
      episodes.push([{xAxis: openSince}, {xAxis: time}]);
      openSince = null;
    }
    if (minute.actual !== null) {
      lowest = Math.min(lowest, minute.actual);
      highest = Math.max(highest, minute.actual);
    }
    if (time === detected) {
      atDetection = minute;
    }
    actual.push([time, minute.actual ?? NaN]);
    expected.push([time, minute.expected ?? NaN]);
    // Stack only the width of the range on its invisible lower bound. NaN leaves a gap.
    lower.push([time, minute.lower ?? NaN]);
    range.push([time, (minute.upper ?? NaN) - (minute.lower ?? NaN)]);
  }

  if (openSince !== null) {
    episodes.push([{xAxis: openSince}, {xAxis: end}]);
  }
  const format = (value: number) => formatValue(series.metric, value);
  // The invisible lower bound and stacked band width aren't user-facing series.
  const summary = [
    t(
      '%s from %s to %s. Observed values ranged from %s to %s.',
      seriesName(series),
      formatDateTime(start),
      formatDateTime(end),
      format(lowest),
      format(highest)
    ),
  ];
  if (atDetection) {
    if (atDetection.actual !== null) {
      summary.push(t('At detection: %s.', format(atDetection.actual)));
    }
    if (atDetection.expected !== null) {
      summary.push(t('Expected: %s.', format(atDetection.expected)));
    }
    if (atDetection.lower !== null && atDetection.upper !== null) {
      summary.push(
        t('Normal range: %s to %s.', format(atDetection.lower), format(atDetection.upper))
      );
    }
  }
  const band = {
    stack: 'range',
    stackStrategy: 'all',
    lineStyle: {opacity: 0},
    symbol: 'none',
    silent: true,
    color: neutral,
    z: 1,
  } as const;

  return (
    <Container role="img" aria-label={summary.join(' ')}>
      <Container aria-hidden>
        <BaseChart
          height={150}
          animation={false}
          isGroupedByDate
          showTimeInTooltip
          start={new Date(start)}
          end={new Date(end)}
          grid={{top: 8, bottom: 4, right: 8}}
          xAxis={{min: start, max: end, splitNumber: 4, axisLabel: {fontSize: 11}}}
          yAxis={{splitNumber: 3, axisLabel: {formatter: format, fontSize: 11}}}
          tooltip={{
            trigger: 'axis',
            appendToBody: true,
            valueFormatter: (value, label, params) => {
              if (!Number.isFinite(value)) {
                return '—';
              }
              if (label === t('Normal range') && params) {
                const minute = minutes[params.dataIndex];
                return minute && minute.lower !== null && minute.upper !== null
                  ? `${format(minute.lower)} – ${format(minute.upper)}`
                  : '—';
              }
              return format(value);
            },
          }}
          series={[
            createLineSeries({
              name: t('Actual'),
              data: actual,
              color: theme.tokens.content.accent,
              lineStyle: {width: 1.5},
              z: 3,
              markLine: markLine({
                silent: true,
                label: {show: false},
                lineStyle: {color: bad, type: 'dashed', width: 1},
                data: [{xAxis: detected}],
              }),
              markArea: {
                silent: true,
                itemStyle: {color: bad, opacity: CHANGE_OPACITY},
                data: episodes,
              },
            }),
            createLineSeries({
              name: t('Expected'),
              data: expected,
              color: neutral,
              lineStyle: {type: 'dashed', width: 1},
            }),
            createLineSeries({...band, data: lower, tooltip: {show: false}}),
            createLineSeries({
              ...band,
              name: t('Normal range'),
              data: range,
              areaStyle: {color: neutral, opacity: RANGE_OPACITY},
            }),
          ]}
        />
      </Container>
    </Container>
  );
}
