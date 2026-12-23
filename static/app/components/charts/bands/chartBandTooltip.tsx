import {Fragment} from 'react';
import styled from '@emotion/styled';

import {Container, Flex, type FlexProps} from '@sentry/scraps/layout';
import {Separator} from '@sentry/scraps/separator';
import {Text} from '@sentry/scraps/text';

import {formatTimeRange} from 'sentry/components/charts/formatChartDateTime';

import type {BandBucket} from './bandShapes';

interface ChartBandTooltipHeadingProps {
  label: React.ReactNode;
  value: React.ReactNode;
  padding?: FlexProps['padding'];
}

export function ChartBandTooltipHeading({
  label,
  value,
  padding = 'lg xl',
}: ChartBandTooltipHeadingProps) {
  return (
    <Flex justify="between" gap="2xl" padding={padding}>
      <Text bold>{label}</Text>
      <Text bold tabular>
        {value}
      </Text>
    </Flex>
  );
}

interface ChartBandTooltipProps {
  sections: React.ReactElement[];
  timezone: string;
  bucket?: BandBucket;
}

export function ChartBandTooltip({bucket, sections, timezone}: ChartBandTooltipProps) {
  return (
    <Fragment>
      <TooltipBody className="tooltip-series">
        {sections.map((section, index) => (
          <Fragment key={index}>
            {index > 0 && <Separator orientation="horizontal" />}
            {section}
          </Fragment>
        ))}
      </TooltipBody>
      {bucket ? (
        <Container className="tooltip-footer tooltip-footer-centered">
          <Text size="xs" variant="muted">
            {formatTimeRange(bucket.start, bucket.end, timezone)}
          </Text>
        </Container>
      ) : null}
      <div className="tooltip-arrow arrow-top" />
    </Fragment>
  );
}

const TooltipBody = styled(Container)`
  &&& {
    padding: 0;
  }
`;
