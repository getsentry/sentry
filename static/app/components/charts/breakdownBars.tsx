import {Fragment} from 'react';
import styled from '@emotion/styled';

import {Flex, Grid} from '@sentry/scraps/layout';
import {Tooltip} from '@sentry/scraps/tooltip';

import {formatPercentage} from 'sentry/utils/number/formatPercentage';

type Point = {
  label: string;
  value: number;
  active?: boolean;
  onClick?: () => void;
  tooltip?: string;
};

type Props = {
  /**
   * The data to display. The caller should order the points
   * in the order they want bars displayed.
   */
  data: Point[];
};

export function BreakdownBars({data}: Props) {
  const total = data.reduce((sum, point) => point.value + sum, 0);
  return (
    <Grid columns="min-content auto" gap="md">
      {data.map((point, i) => {
        const bar = (
          <Fragment>
            <Bar
              style={{width: `${((point.value / total) * 100).toFixed(2)}%`}}
              active={point.active}
            />
            <Label>{point.label}</Label>
          </Fragment>
        );
        return (
          <Fragment key={`${i}:${point.label}`}>
            <Percentage>{formatPercentage(point.value / total, 0)}</Percentage>
            <Flex
              align="center"
              position="relative"
              padding="0 md"
              data-test-id={`status-${point.label}`}
              cursor={point.onClick ? 'pointer' : 'default'}
              onClick={point.onClick}
            >
              {point.tooltip ? <Tooltip title={point.tooltip}>{bar}</Tooltip> : bar}
            </Flex>
          </Fragment>
        );
      })}
    </Grid>
  );
}

const Percentage = styled('div')`
  font-size: ${p => p.theme.font.size.xl};
  text-align: right;
`;

const Label = styled('span')`
  position: relative;
  color: ${p => p.theme.tokens.content.primary};
  z-index: 2;
  font-size: ${p => p.theme.font.size.sm};
`;

const Bar = styled('div')<{active?: boolean}>`
  border-radius: 2px;
  background-color: ${p =>
    p.active
      ? p.theme.tokens.dataviz.semantic.accent
      : p.theme.tokens.dataviz.semantic.neutral};
  position: absolute;
  top: 0;
  left: 0;
  z-index: 1;
  height: 100%;
  width: 0%;
`;
