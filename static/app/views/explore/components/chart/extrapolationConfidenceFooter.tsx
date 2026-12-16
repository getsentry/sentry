import {Fragment} from 'react';

import {Flex} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';
import {Text} from '@sentry/scraps/text';

import {tct} from 'sentry/locale';
import {ContinuousTimeSeries} from 'sentry/views/dashboards/widgets/timeSeriesWidget/plottables/continuousTimeSeries';
import type {Plottable} from 'sentry/views/dashboards/widgets/timeSeriesWidget/plottables/plottable';
import {isSamplingSensitiveAggregate} from 'sentry/views/explore/utils';
import {parseConditionalAggregate} from 'sentry/views/explore/utils/parseConditionalAggregate';

import {WarningIcon} from './placeholder';

const DATA_CONFIDENCE_DOCS_URL =
  'https://docs.sentry.io/concepts/key-terms/extrapolation/#data-confidence';

interface ExtrapolationConfidenceFooterProps {
  plottables: Plottable[];
}

/**
 * Summarizes the confidence of a chart's plottables. Shows a warning when any plotted data is low confidence, and names any sampled aggregates that can't be extrapolated reliably.
 */
export function ExtrapolationConfidenceFooter({
  plottables,
}: ExtrapolationConfidenceFooterProps) {
  if (!hasLowConfidencePlottables(plottables)) {
    return null;
  }

  const aggregateNames = getSampledSensitiveAggregateNames(plottables);
  const link = <ExternalLink href={DATA_CONFIDENCE_DOCS_URL} />;

  return (
    <Flex align="center" gap="xs">
      <WarningIcon />
      <Text size="sm" variant="muted">
        {aggregateNames.length > 0
          ? tct('[aggregates] data is of low confidence. [link:Learn more]', {
              aggregates: aggregateNames.map((name, index) => (
                <Fragment key={name}>
                  {index > 0 && ', '}
                  <Text as="span" size="sm" monospace>
                    {name}
                  </Text>
                </Fragment>
              )),
              link,
            })
          : tct('Data is of low confidence. [link:Learn more]', {link})}
      </Text>
    </Flex>
  );
}

/**
 * Whether `ExtrapolationConfidenceFooter` would render anything. Lets callers skip the footer slot entirely, since an empty slot still draws its chrome.
 */
export function hasLowConfidencePlottables(plottables: Plottable[]): boolean {
  return (
    plottables.some(
      plottable => plottable.confidence === 'low' || plottable.confidence === 'mixed'
    ) || getSampledSensitiveAggregateNames(plottables).length > 0
  );
}

/**
 * Names of aggregates like `max` or `count_unique` that are plotted from sampled data. Sentry can't extrapolate them or estimate their confidence, so any sampling makes them unreliable.
 */
function getSampledSensitiveAggregateNames(plottables: Plottable[]): string[] {
  const names = new Set<string>();

  for (const plottable of plottables) {
    if (
      !(plottable instanceof ContinuousTimeSeries) ||
      plottable.confidence === 'full' ||
      !isSamplingSensitiveAggregate(plottable.timeSeries.yAxis)
    ) {
      continue;
    }

    const name = parseConditionalAggregate(plottable.timeSeries.yAxis)?.name;
    if (name) {
      names.add(name);
    }
  }

  return [...names];
}
