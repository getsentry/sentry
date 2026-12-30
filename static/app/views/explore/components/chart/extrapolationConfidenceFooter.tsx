import {Fragment} from 'react';

import {Flex} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';
import {Text} from '@sentry/scraps/text';

import {tct} from 'sentry/locale';
import {plottablesSampledSensitiveAggregates} from 'sentry/views/dashboards/widgets/plottablesSampledSensitiveAggregates';
import type {Plottable} from 'sentry/views/dashboards/widgets/timeSeriesWidget/plottables/plottable';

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
  if (!shouldShowExtrapolationConfidenceFooter(plottables)) {
    return null;
  }

  const sampledSensitiveAggregates = plottablesSampledSensitiveAggregates(plottables);
  const link = <ExternalLink href={DATA_CONFIDENCE_DOCS_URL} />;

  return (
    <Flex align="center" gap="xs">
      <WarningIcon />
      <Text size="sm" variant="muted">
        {sampledSensitiveAggregates.length > 0
          ? tct('[aggregates] data is of low confidence. [link:Learn more]', {
              aggregates: sampledSensitiveAggregates.map((name, index) => (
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
export function shouldShowExtrapolationConfidenceFooter(
  plottables: Plottable[]
): boolean {
  return (
    hasLowConfidencePlottables(plottables) ||
    plottablesSampledSensitiveAggregates(plottables).length > 0
  );
}

/**
 * Whether any plottable has low confidence data, i.e., data the chart can mark as low confidence.
 */
export function hasLowConfidencePlottables(
  plottables: Array<Pick<Plottable, 'confidence'>>
): boolean {
  return plottables.some(
    plottable => plottable.confidence === 'low' || plottable.confidence === 'mixed'
  );
}
