import {Grid} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {TermOperator} from 'sentry/components/searchSyntax/parser';
import {prettifyTagKey} from 'sentry/utils/fields';
import type {GlobalFilter} from 'sentry/views/dashboards/types';

import {getOperatorLabel} from './operatorLabels';

type NumericFilterSelectorTriggerProps = {
  globalFilter: GlobalFilter;
  globalFilterOperator: TermOperator;
  globalFilterValue: string;
};

function NumericFilterSelectorTrigger({
  globalFilter,
  globalFilterOperator,
  globalFilterValue,
}: NumericFilterSelectorTriggerProps) {
  const {tag} = globalFilter;

  return (
    <ButtonLabel>
      {prettifyTagKey(tag.key)} {getOperatorLabel(globalFilterOperator)}{' '}
      <Text bold={false} variant="inherit">
        {globalFilterValue}
      </Text>
    </ButtonLabel>
  );
}

type BetweenFilterSelectorTriggerProps = {
  globalFilter: GlobalFilter;
  lowerBound: string;
  upperBound: string;
};

function BetweenFilterSelectorTrigger({
  globalFilter,
  lowerBound,
  upperBound,
}: BetweenFilterSelectorTriggerProps) {
  const {tag} = globalFilter;
  const operatorLabel = getOperatorLabel(TermOperator.LESS_THAN_EQUAL);

  return (
    <ButtonLabel>
      <Text bold={false} variant="inherit">
        {lowerBound}
      </Text>{' '}
      {operatorLabel} {prettifyTagKey(tag.key)} {operatorLabel}{' '}
      <Text bold={false} variant="inherit">
        {upperBound}
      </Text>
    </ButtonLabel>
  );
}

function ButtonLabel({children}: {children: React.ReactNode}) {
  return (
    <Grid as="span" display="inline-grid" columns="1fr auto" align="center" width="100%">
      <Text as="div" align="left" density="default" variant="inherit" ellipsis>
        {children}
      </Text>
    </Grid>
  );
}

export {NumericFilterSelectorTrigger, BetweenFilterSelectorTrigger};
