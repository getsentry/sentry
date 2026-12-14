import styled from '@emotion/styled';
import {IconArrow} from '@sentry/icons/arrow';

import {Text} from '@sentry/scraps/text';

import {
  ColorizedRating,
  getPolarity,
  getPolarityRating,
  type Polarity,
} from 'sentry/components/percentChange';
import {DEFAULT_FIELD} from 'sentry/views/dashboards/widgets/common/settings';
import type {TabularRow} from 'sentry/views/dashboards/widgets/common/types';

import {DEEMPHASIS_VARIANT, LOADING_PLACEHOLDER} from './settings';

interface DifferenceToPreviousPeriodValueProps {
  previousPeriodValue: number;
  renderer: (datum: TabularRow) => React.ReactNode;
  value: number;
  field?: string;
  preferredPolarity?: Polarity;
}

export function DifferenceToPreviousPeriodValue({
  value: currentValue,
  previousPeriodValue: previousValue,
  preferredPolarity = '',
  field = DEFAULT_FIELD,
  renderer,
}: DifferenceToPreviousPeriodValueProps) {
  if (typeof currentValue !== 'number' || typeof previousValue !== 'number') {
    return <Text variant={DEEMPHASIS_VARIANT}>{LOADING_PLACEHOLDER}</Text>;
  }

  const difference = currentValue - previousValue;
  const polarity = getPolarity(difference);
  const rating = getPolarityRating(polarity, preferredPolarity);

  const directionMarker = getDifferenceDirectionMarker(difference);

  // Create a fake data row so we can pass it to field renderers. Omit the +/- sign since the direction marker will indicate it
  const differenceAsDatum = {[field ?? 'unknown']: Math.abs(difference)};

  return (
    <Difference rating={rating}>
      <DifferenceText>{directionMarker}</DifferenceText>
      <DifferenceText>{renderer(differenceAsDatum)}</DifferenceText>
    </Difference>
  );
}

const Difference = styled(ColorizedRating)`
  display: flex;
  gap: ${p => p.theme.space['2xs']};
  margin-bottom: 6cqh;

  @container (min-height: 50px) {
    margin-bottom: 10cqh;
  }
`;

const DifferenceText = styled('div')`
  font-size: ${p => p.theme.font.size.md};

  @container (min-height: 50px) {
    font-size: clamp(14px, calc(10px + 4cqi), 30cqh);
  }
`;

function getDifferenceDirectionMarker(difference: number) {
  if (difference > 0) {
    return <IconArrow size="xs" />;
  }

  if (difference < 0) {
    return <IconArrow direction="down" size="xs" />;
  }

  return null;
}
