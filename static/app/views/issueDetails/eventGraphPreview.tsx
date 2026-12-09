import {useCallback, useState} from 'react';
import styled from '@emotion/styled';

import {formatDateTime} from '@sentry/scraps/dateTime';
import {Flex} from '@sentry/scraps/layout';
import {useResolvedTheme} from '@sentry/scraps/theme';

import {computeShortInterval, type DateTimeObject} from 'sentry/components/charts/utils';
import {formatAbbreviatedNumber} from 'sentry/utils/formatters';

export const EVENT_GRAPH_HEIGHT = 100;

// The numbers below mirror the layout echarts gives the real chart, so that
// swapping one for the other doesn't visibly move anything.
const GRID_LEFT = 8;
const GRID_RIGHT = 8;
const GRID_TOP = 20;
const AXIS_LABEL_MARGIN = 8;
const AXIS_FONT_SIZE = 12;
// Average advance of a character at the axis font size, since SVG text can't
// be measured before it's rendered
const AXIS_CHAR_WIDTH = 6.6;
const BAR_WIDTH_RATIO = 0.8;
const BAR_RADIUS = 2;
const BUBBLE_SIZE = 4;
const BUBBLE_PADDING = 2;
const X_AXIS_TICK_COUNT = 5;
const LEGEND_STYLE = {top: 4, right: 8, gap: 12};

const MINUTE = 60_000;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;
const X_AXIS_STEPS = [
  MINUTE,
  5 * MINUTE,
  10 * MINUTE,
  15 * MINUTE,
  30 * MINUTE,
  HOUR,
  2 * HOUR,
  3 * HOUR,
  6 * HOUR,
  12 * HOUR,
  DAY,
  2 * DAY,
  3 * DAY,
  7 * DAY,
  14 * DAY,
  30 * DAY,
];

interface SeriesPoint {
  name: number;
  value: number;
}

export interface EventGraphPreviewSeries {
  color: string;
  data: SeriesPoint[];
}

export interface EventGraphPreviewMarker {
  color: string;
  opacity: number;
  time: number;
}

interface EventGraphPreviewBubble {
  end: number;
  opacity: number;
  start: number;
}

export interface EventGraphPreviewLegendItem {
  color: string;
  label: string;
  name: string;
  selected: boolean;
}

interface EventGraphPreviewProps {
  /**
   * Release bubbles drawn between the bars and the x-axis. `null` leaves out
   * the strip they sit in.
   */
  bubbles: EventGraphPreviewBubble[] | null;
  datetime: DateTimeObject;
  legendItems: EventGraphPreviewLegendItem[];
  /**
   * Vertical lines, like the current event and feature flag changes
   */
  markers: EventGraphPreviewMarker[];
  onLegendToggle: (name: string) => void;
  /**
   * Bar series, drawn in order on top of each other
   */
  series: EventGraphPreviewSeries[];
  utc: boolean;
}

/**
 * The y-axis echarts picks for `splitNumber: 2, minInterval: 1`
 * https://github.com/apache/echarts/blob/master/src/util/number.ts (`nice`)
 */
function getYAxis(dataMax: number) {
  if (dataMax <= 0) {
    return {interval: 1, max: 1};
  }
  const rawInterval = dataMax / 2;
  const magnitude = 10 ** Math.floor(Math.log10(rawInterval));
  const fraction = rawInterval / magnitude;
  const niceFraction =
    fraction < 1.5 ? 1 : fraction < 2.5 ? 2 : fraction < 4 ? 3 : fraction < 7 ? 5 : 10;
  const interval = Math.max(niceFraction * magnitude, 1);
  return {interval, max: Math.ceil(dataMax / interval) * interval};
}

function getXAxisTicks(minTime: number, maxTime: number, utc: boolean) {
  const approxStep = (maxTime - minTime) / X_AXIS_TICK_COUNT;
  const step = X_AXIS_STEPS.find(candidate => candidate >= approxStep) ?? 30 * DAY;

  const cursor = new Date(minTime);
  if (utc) {
    cursor.setUTCHours(0, 0, 0, 0);
  } else {
    cursor.setHours(0, 0, 0, 0);
  }

  const ticks: number[] = [];
  // Whole days are stepped by calendar day so that they stay on midnight
  // across a daylight saving change
  const stepDays = step >= DAY ? step / DAY : 0;
  while (cursor.getTime() <= maxTime) {
    if (cursor.getTime() >= minTime) {
      ticks.push(cursor.getTime());
    }
    if (stepDays && utc) {
      cursor.setUTCDate(cursor.getUTCDate() + stepDays);
    } else if (stepDays) {
      cursor.setDate(cursor.getDate() + stepDays);
    } else {
      cursor.setTime(cursor.getTime() + step);
    }
  }
  return ticks;
}

function getBarsPath({
  data,
  barWidth,
  bottom,
  getX,
  getY,
}: {
  barWidth: number;
  bottom: number;
  data: SeriesPoint[];
  getX: (time: number) => number;
  getY: (value: number) => number;
}) {
  let path = '';
  for (const point of data) {
    if (point.value <= 0) {
      continue;
    }
    const left = getX(point.name) - barWidth / 2;
    const top = getY(point.value);
    const radius = Math.min(BAR_RADIUS, barWidth / 2, bottom - top);
    path +=
      `M${left} ${bottom}V${top + radius}` +
      `Q${left} ${top} ${left + radius} ${top}` +
      `H${left + barWidth - radius}` +
      `Q${left + barWidth} ${top} ${left + barWidth} ${top + radius}` +
      `V${bottom}Z`;
  }
  return path;
}

/**
 * A static drawing of the event graph that needs no charting library. It
 * stands in for the real chart until someone interacts with the graph.
 */
export function EventGraphPreview({
  bubbles,
  datetime,
  legendItems,
  markers,
  onLegendToggle,
  series,
  utc,
}: EventGraphPreviewProps) {
  const theme = useResolvedTheme();
  const [width, setWidth] = useState(0);

  const measureRef = useCallback((element: HTMLDivElement) => {
    setWidth(element.clientWidth);
    const observer = new ResizeObserver(() => setWidth(element.clientWidth));
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  const points = series.at(-1)?.data ?? [];
  const firstPoint = points[0];
  const lastPoint = points.at(-1);

  let chart: React.ReactNode = null;
  if (width > 0 && firstPoint && lastPoint) {
    const bucketSize = points[1] ? points[1].name - firstPoint.name : 0;
    // Bars are centered on their timestamp, so the axis runs half a bar past
    // the first and the last one
    const minTime = firstPoint.name - bucketSize / 2;
    const maxTime = lastPoint.name + bucketSize / 2;

    const dataMax = Math.max(
      ...series.flatMap(({data}) => data.map(point => point.value))
    );
    const yAxis = getYAxis(dataMax);
    const yTicks: number[] = [];
    for (let value = 0; value <= yAxis.max; value += yAxis.interval) {
      yTicks.push(value);
    }
    const yLabels = yTicks.map(value => formatAbbreviatedNumber(value));
    const yLabelWidth = Math.max(...yLabels.map(label => label.length)) * AXIS_CHAR_WIDTH;

    const plotLeft = GRID_LEFT + yLabelWidth + AXIS_LABEL_MARGIN;
    const plotRight = width - GRID_RIGHT;
    const plotWidth = Math.max(plotRight - plotLeft, 0);
    const bubbleStrip = bubbles ? BUBBLE_SIZE + BUBBLE_PADDING * 2 : 0;
    const plotBottom =
      EVENT_GRAPH_HEIGHT -
      AXIS_LABEL_MARGIN -
      AXIS_FONT_SIZE -
      (bubbles ? bubbleStrip + 1 : 0);
    const plotHeight = plotBottom - GRID_TOP;
    // The x-axis line sits below the release bubbles
    const axisLineY = plotBottom + (bubbles ? bubbleStrip - 1 : 0);

    const timeSpan = maxTime - minTime;
    const getX = (time: number) =>
      timeSpan > 0
        ? plotLeft + ((time - minTime) / timeSpan) * plotWidth
        : plotLeft + plotWidth / 2;
    const getY = (value: number) => plotBottom - (value / yAxis.max) * plotHeight;
    const barWidth = (plotWidth / points.length) * BAR_WIDTH_RATIO;

    const showDate = !computeShortInterval(datetime);
    const timezone = utc ? 'UTC' : undefined;
    let lastLabelEnd = plotLeft;
    const xLabels: Array<{label: string; x: number}> = [];
    for (const tick of timeSpan > 0 ? getXAxisTicks(minTime, maxTime, utc) : []) {
      const time = formatDateTime(tick, {
        mode: 'time',
        precision: 'minute',
        showTimezone: false,
        timezone,
      });
      const label = showDate
        ? `${formatDateTime(tick, {mode: 'date', year: 'never', showTimezone: false, timezone})} ${time}`
        : time;
      const x = getX(tick);
      const halfWidth = (label.length * AXIS_CHAR_WIDTH) / 2;
      // Like `hideOverlap` and hiding the min and max labels on the real axis
      if (x - halfWidth < lastLabelEnd || x + halfWidth > plotRight) {
        continue;
      }
      lastLabelEnd = x + halfWidth + AXIS_LABEL_MARGIN;
      xLabels.push({label, x});
    }

    chart = (
      <svg
        width={width}
        height={EVENT_GRAPH_HEIGHT}
        aria-hidden
        display="block"
        fontFamily={theme.font.family.sans}
        fontSize={AXIS_FONT_SIZE}
        fill={theme.tokens.content.secondary}
      >
        {yTicks.map((value, index) => (
          <g key={value}>
            {value > 0 && (
              <line
                x1={plotLeft}
                x2={plotRight}
                y1={getY(value)}
                y2={getY(value)}
                stroke={theme.colors.gray300}
                strokeOpacity={0.3}
                shapeRendering="crispEdges"
              />
            )}
            <text
              x={plotLeft - AXIS_LABEL_MARGIN}
              y={getY(value)}
              textAnchor="end"
              dominantBaseline="central"
            >
              {yLabels[index]}
            </text>
          </g>
        ))}
        {series.map(({color, data}, index) => (
          <path
            key={index}
            d={getBarsPath({data, barWidth, bottom: plotBottom, getX, getY})}
            fill={color}
          />
        ))}
        {markers.map(({color, opacity, time}, index) =>
          time >= minTime && time <= maxTime ? (
            <line
              key={index}
              x1={getX(time)}
              x2={getX(time)}
              y1={GRID_TOP}
              y2={plotBottom}
              stroke={color}
              strokeOpacity={opacity}
              shapeRendering="crispEdges"
            />
          ) : null
        )}
        {bubbles?.map(({start, end, opacity}) => {
          const bubbleWidth = getX(end) - getX(start);
          return (
            <rect
              key={start}
              // Centered on the bucket's start, like the bars are
              x={getX(start) - bubbleWidth / 2 + BUBBLE_PADDING / 2}
              y={plotBottom + BUBBLE_PADDING}
              width={Math.max(bubbleWidth - BUBBLE_PADDING, 0)}
              height={BUBBLE_SIZE}
              fill={theme.tokens.graphics.accent.vibrant}
              fillOpacity={opacity}
            />
          );
        })}
        <line
          x1={plotLeft}
          x2={plotRight}
          y1={axisLineY}
          y2={axisLineY}
          stroke={theme.tokens.content.secondary}
          shapeRendering="crispEdges"
        />
        {xLabels.map(({label, x}) => (
          <text
            key={x}
            x={x}
            y={axisLineY + AXIS_LABEL_MARGIN + AXIS_FONT_SIZE / 2}
            textAnchor="middle"
            dominantBaseline="central"
          >
            {label}
          </text>
        ))}
      </svg>
    );
  }

  return (
    <PreviewContainer ref={measureRef} data-test-id="event-graph-preview">
      {chart}
      {legendItems.length > 0 && (
        <Flex position="absolute" style={LEGEND_STYLE}>
          {legendItems.map(({name, label, color, selected}) => (
            <LegendButton
              key={name}
              type="button"
              aria-pressed={selected}
              onClick={() => onLegendToggle(name)}
            >
              <LegendDot style={{background: selected ? color : 'currentColor'}} />
              {label}
            </LegendButton>
          ))}
        </Flex>
      )}
    </PreviewContainer>
  );
}

const PreviewContainer = styled('div')`
  position: absolute;
  inset: 0;
  overflow: hidden;
`;

// eslint-disable-next-line @sentry/scraps/prefer-primitives -- Mirrors the echarts legend item, which is not a scraps Button.
const LegendButton = styled('button')`
  display: flex;
  align-items: center;
  gap: 5px;
  padding: 0;
  border: 0;
  background: none;
  font-family: ${p => p.theme.font.family.sans};
  font-size: 11px;
  line-height: 14px;
  color: ${p => p.theme.tokens.content.secondary};
  cursor: pointer;

  &[aria-pressed='true'] {
    color: ${p => p.theme.tokens.content.primary};
  }
`;

const LegendDot = styled('span')`
  width: 8px;
  height: 8px;
  border-radius: 50%;
`;
