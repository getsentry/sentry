import {Fragment, useRef, useState} from 'react';
import {css, useTheme} from '@emotion/react';
import styled from '@emotion/styled';
import type {Location} from 'history';

import {Flex} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';

import {t} from 'sentry/locale';
import {useLocation} from 'sentry/utils/useLocation';
import {useMouseTracking} from 'sentry/utils/useMouseTracking';
import {ORDER} from 'sentry/views/insights/browser/webVitals/types';
import type {
  ProjectScore,
  WebVitals,
} from 'sentry/views/insights/browser/webVitals/types';
import {getWeights} from 'sentry/views/insights/browser/webVitals/utils/getWeights';
import {useModuleURL} from 'sentry/views/insights/common/utils/useModuleURL';

import {PerformanceScoreRing} from './performanceScoreRing';

type Coordinates = {x: number; y: number};

type Props = {
  projectScore: ProjectScore;
  ringBackgroundColors: readonly string[];
  ringSegmentColors: readonly string[];
  text: React.ReactNode;
  autoSize?: boolean;
};

type WebVitalLabelProps = {
  coordinates: Coordinates;
  location: Location;
  webVital: WebVitals;
};

function WebVitalLabel({location, webVital, coordinates}: WebVitalLabelProps) {
  const moduleURL = useModuleURL('vital');

  return (
    <Link to={{pathname: moduleURL, query: {...location.query, webVital}}} disabled>
      <ProgressRingText x={coordinates.x} y={coordinates.y}>
        {webVital}
      </ProgressRingText>
    </Link>
  );
}

export function PerformanceScoreRingWithTooltips({
  projectScore,
  ringBackgroundColors,
  ringSegmentColors,
  text,
  autoSize = false,
}: Props) {
  const width = 220;
  const height = 200;
  const size = 140;
  const x = 40;
  const y = autoSize ? (height - size) / 2 : 25;
  const theme = useTheme();
  const location = useLocation();
  const [mousePosition, setMousePosition] = useState({x: 0, y: 0});
  const elem = useRef<HTMLDivElement>(null);
  const mouseTrackingProps = useMouseTracking({
    elem,
    onPositionChange: args => {
      if (args) {
        const {left, top} = args;
        setMousePosition({x: left, y: top});
      }
    },
  });
  const [webVitalTooltip, setWebVitalTooltip] = useState<WebVitals | null>(null);

  const ringSegmentOrder = ORDER;

  const weights = getWeights(ORDER.filter(webVital => projectScore[`${webVital}Score`]));

  const coordinates = calculateLabelCoordinates(size, x, y, 16, weights, 14, 4);

  return (
    <ProgressRingContainer
      ref={elem}
      {...mouseTrackingProps}
      style={autoSize ? {width: '100%', height: '100%'} : undefined}
    >
      {webVitalTooltip && (
        <PerformanceScoreRingTooltip x={mousePosition.x} y={mousePosition.y}>
          <Flex justify="between" align="center">
            <span>
              <Dot
                color={ringBackgroundColors[ringSegmentOrder.indexOf(webVitalTooltip)]!}
              />
              {webVitalTooltip.toUpperCase()} {t('Opportunity')}
            </span>
            <TooltipValue>
              {100 - (projectScore[`${webVitalTooltip}Score`] ?? 0)}
            </TooltipValue>
          </Flex>
          <Flex justify="between" align="center">
            <span>
              <Dot
                color={ringSegmentColors[ringSegmentOrder.indexOf(webVitalTooltip)]!}
              />
              {webVitalTooltip.toUpperCase()} {t('Score')}
            </span>
            <TooltipValue>{projectScore[`${webVitalTooltip}Score`]}</TooltipValue>
          </Flex>
          <PerformanceScoreRingTooltipArrow />
        </PerformanceScoreRingTooltip>
      )}
      <svg
        height={autoSize ? '100%' : height}
        width={autoSize ? '100%' : width}
        viewBox={`0 0 ${width} ${height}`}
      >
        <Fragment>
          {Object.keys(weights).map((key, index) => {
            const webVital = key as WebVitals;
            if (weights[webVital] > 0 && coordinates[webVital] !== undefined) {
              return (
                <WebVitalLabel
                  location={location}
                  key={`webVitalLabel-${key}-${index}`}
                  webVital={webVital}
                  coordinates={coordinates[webVital]}
                />
              );
            }
            return null;
          })}
        </Fragment>
        <PerformanceScoreRing
          values={[
            {
              value: (projectScore.lcpScore ?? 0) * weights.lcp * 0.01,
              maxValue: weights.lcp,
              key: 'lcp',
              onHoverActions: () => setWebVitalTooltip('lcp'),
            },
            {
              value: (projectScore.fcpScore ?? 0) * weights.fcp * 0.01,
              maxValue: weights.fcp,
              key: 'fcp',
              onHoverActions: () => setWebVitalTooltip('fcp'),
            },
            {
              value: (projectScore.inpScore ?? 0) * weights.inp * 0.01,
              maxValue: weights.inp,
              key: 'inp',
              onHoverActions: () => setWebVitalTooltip('inp'),
            },
            {
              value: (projectScore.clsScore ?? 0) * weights.cls * 0.01,
              maxValue: weights.cls,
              key: 'cls',
              onHoverActions: () => setWebVitalTooltip('cls'),
            },
            {
              value: (projectScore.ttfbScore ?? 0) * weights.ttfb * 0.01,
              maxValue: weights.ttfb,
              key: 'ttfb',
              onHoverActions: () => setWebVitalTooltip('ttfb'),
            },
          ]}
          text={text}
          size={size}
          barWidth={16}
          // oxlint-disable-next-line react/todo
          textCss={p => css`
            font-size: ${p.theme.font.size['3xl']};
            font-weight: ${theme.font.weight.sans.medium};
            color: ${theme.tokens.content.primary};
          `}
          segmentColors={ringSegmentColors}
          backgroundColors={ringBackgroundColors}
          x={x}
          y={y}
          onUnhover={() => setWebVitalTooltip(null)}
        />
      </svg>
    </ProgressRingContainer>
  );
}

function calculateLabelCoordinates(
  size: number,
  x: number,
  y: number,
  barWidth: number,
  weights: Record<WebVitals, number>,
  labelHeightPadding: number,
  radiusPadding: number
) {
  const radius = size / 2 + barWidth + radiusPadding;
  const center = {x: x + size / 2, y: y + size / 2 + labelHeightPadding / 2};
  const sumMaxValues = Object.values(weights).reduce((acc, val) => acc + val, 0);
  const BASE_ANGLE = -90;
  const weightToAngle = (weight: number) => (weight / sumMaxValues) * 360;
  const angles = ORDER.map(webVital => weightToAngle(weights[webVital]));
  const coordinates = angles.map((angle, index) => {
    const previousAngles = angles.slice(0, index).reduce((acc, value) => acc + value, 0);
    const segmentX =
      center.x +
      radius * Math.cos(((BASE_ANGLE + previousAngles + angle / 2) * Math.PI) / 180);
    const segmentY =
      center.y +
      radius * Math.sin(((BASE_ANGLE + previousAngles + angle / 2) * Math.PI) / 180);
    return {x: segmentX, y: segmentY};
  });

  const results: Partial<Record<WebVitals, {x: number; y: number}>> = {};
  ORDER.forEach((webVital, index) => {
    results[webVital] = {x: coordinates[index]!.x, y: coordinates[index]!.y};
  });
  return results;
}

const ProgressRingContainer = styled('div')``;

const ProgressRingText = styled('text')`
  font-size: ${p => p.theme.font.size.md};
  fill: ${p => p.theme.tokens.content.primary};
  font-weight: ${p => p.theme.font.weight.sans.medium};
  text-transform: uppercase;
  text-anchor: middle;
`;

// Hover element on mouse
const PerformanceScoreRingTooltip = styled('div')<{x: number; y: number}>`
  position: absolute;
  z-index: ${p => p.theme.zIndex.tooltip};
  background: ${p => p.theme.tokens.background.primary};
  border-radius: ${p => p.theme.radius.md};
  border: 1px solid ${p => p.theme.tokens.border.primary};
  transform: translate3d(${p => p.x - 100}px, ${p => p.y - 74}px, 0px);
  padding: ${p => p.theme.space.md} ${p => p.theme.space.xl};
  width: 200px;
  height: 60px;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
`;

const PerformanceScoreRingTooltipArrow = styled('div')`
  top: 100%;
  left: 50%;
  position: absolute;
  pointer-events: none;
  border-left: 8px solid transparent;
  border-right: 8px solid transparent;
  /* oxlint-disable-next-line @sentry/scraps/use-semantic-token */
  border-top: 8px solid ${p => p.theme.tokens.background.primary};
  margin-left: -8px;
  &:before {
    border-left: 8px solid transparent;
    border-right: 8px solid transparent;
    border-top: 8px solid ${p => p.theme.tokens.border.transparent.neutral.muted};
    content: '';
    display: block;
    position: absolute;
    top: -7px;
    left: -8px;
    z-index: -1;
  }
`;

const Dot = styled('span')<{color: string}>`
  display: inline-block;
  margin-right: ${p => p.theme.space.xs};
  border-radius: 10px;
  width: 10px;
  height: 10px;
  background-color: ${p => p.color};
`;

const TooltipValue = styled('span')`
  color: ${p => p.theme.tokens.content.secondary};
`;
