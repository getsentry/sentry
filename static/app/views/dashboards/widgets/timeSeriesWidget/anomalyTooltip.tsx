import {Fragment, type ReactNode} from 'react';
import styled from '@emotion/styled';
import {IconClock} from '@sentry/icons/clock';
import moment from 'moment-timezone';

import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';
import {getUserTimezone, shouldUse24Hours} from 'sentry/utils/dates';
import {smartRound} from 'sentry/views/detectors/hooks/useMetricDetectorAnomalyThresholds';

import type {AnomalyAtTimestamp} from './plottables/anomalies';

interface AnomalyTooltipOptions {
  formatValue: (value: number) => string;
  /**
   * ECharts takes the tooltip as an HTML string, so the rows are rendered to one
   */
  renderToString: (node: ReactNode) => string;
  utc: boolean;
}

function formatTime(timestamp: number, utc: boolean): string {
  const date = utc ? moment.utc(timestamp) : moment.tz(timestamp, getUserTimezone());
  return date.format(shouldUse24Hours() ? 'MMM DD HH:mm' : 'MMM DD h:mma');
}

/**
 * How far a value is above the threshold, in red, to show before the value.
 * Shown for any value above it, anomalous or not. Empty otherwise.
 */
export function renderAnomalyDelta(
  value: number,
  at: AnomalyAtTimestamp | null,
  {formatValue, renderToString}: Omit<AnomalyTooltipOptions, 'utc'>
): string {
  if (!at || at.threshold === null || value <= at.threshold) {
    return '';
  }
  return renderToString(
    <Container as="span" paddingRight="md">
      <Text variant="danger" trim={false}>
        {/* Prophet's bounds aren't whole numbers, so round them like detector charts do */}
        +{formatValue(smartRound(value - at.threshold))}
      </Text>
    </Container>
  );
}

function PeriodRow({label, time}: {label: string; time: string}) {
  return (
    <Flex justify="between" align="center" gap="xl">
      <Flex as="span" align="center" gap="sm">
        <IconClock size="xs" variant="muted" />
        <Text>{label}</Text>
      </Flex>
      <Text>{time}</Text>
    </Flex>
  );
}

/**
 * The threshold, and when the anomaly started and ended, for a tooltip over an
 * anomaly. Empty outside anomalies.
 */
export function renderAnomalyDetails(
  at: AnomalyAtTimestamp | null,
  {formatValue, renderToString, utc}: AnomalyTooltipOptions
): string {
  if (!at?.anomaly) {
    return '';
  }
  const {range, isOngoing} = at.anomaly;

  // Each top level row is laid out by the tooltip's `.tooltip-series > div` rule,
  // the same as the series rows above it
  return renderToString(
    <Fragment>
      {at.threshold === null ? null : (
        <Flex justify="between" align="baseline">
          <Flex as="span" align="center" gap="xs">
            <Container
              as="span"
              display="inline-block"
              width="10px"
              height="10px"
              radius="full"
              borderColor="primary"
            />
            <Text>{t('threshold')}</Text>
          </Flex>
          <Text>{formatValue(smartRound(at.threshold))}</Text>
        </Flex>
      )}
      <PeriodSection>
        <Stack width="100%">
          <PeriodRow label={t('Started')} time={formatTime(range.start, utc)} />
          <PeriodRow
            label={t('Ended')}
            time={isOngoing ? t('Ongoing') : formatTime(range.end, utc)}
          />
        </Stack>
      </PeriodSection>
    </Fragment>
  );
}

/**
 * Runs its divider across the tooltip's padding, which layout primitives can't
 * do since they don't take negative margins
 */
const PeriodSection = styled('div')`
  border-top: solid 1px ${p => p.theme.tokens.border.secondary};
  margin: ${p => p.theme.space.md} calc(-1 * ${p => p.theme.space.xl}) 0;
  padding: ${p => p.theme.space.md} ${p => p.theme.space.xl} 0;
`;
