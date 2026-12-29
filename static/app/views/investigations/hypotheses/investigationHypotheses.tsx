import {IconEllipsis} from '@sentry/icons/ellipsis';

import {DropdownMenu} from '@sentry/scraps/dropdownMenu';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {Text} from '@sentry/scraps/text';

import {t, tn} from 'sentry/locale';
import {humanize} from 'sentry/utils/string/humanize';
import type {
  InvestigationHypothesis,
  InvestigationHypothesisStatus,
} from 'sentry/views/investigations/types';
import {SeerEmbedBlock} from 'sentry/views/seer/markdown/embeds/components/seerEmbedBlock';

/**
 * Shared by the row and its placeholder so the panel keeps its shape when the
 * first hypothesis lands — only its contents change. Uses the same card as the
 * report's query blocks.
 */
export function HypothesesPanel({
  children,
  defaultExpanded,
  hypotheses = [],
  onAskSeer,
}: {
  children: React.ReactNode;
  defaultExpanded?: boolean;
  hypotheses?: InvestigationHypothesis[];
  onAskSeer?: () => void;
}) {
  const tally = getHypothesisTally(hypotheses);

  return (
    <SeerEmbedBlock
      actions={
        onAskSeer ? (
          <DropdownMenu
            position="bottom-end"
            usePortal
            trigger={triggerProps => (
              <OverlayTrigger.IconButton
                {...triggerProps}
                size="zero"
                variant="transparent"
                icon={<IconEllipsis size="xs" />}
                aria-label={t('Actions for hypotheses')}
              />
            )}
            items={[{key: 'ask-seer', label: t('Ask Seer'), onAction: onAskSeer}]}
          />
        ) : null
      }
      defaultExpanded={defaultExpanded}
      status={
        tally ? (
          <Text size="sm" variant="muted" bold={false} wrap="nowrap">
            {tally}
          </Text>
        ) : null
      }
      testId="investigation-run-panel"
      title={t('Hypotheses')}
    >
      {children}
    </SeerEmbedBlock>
  );
}

/**
 * Order and labels for the tally. Pending and investigating count together.
 */
const TALLY_ORDER: Array<{
  label: (count: number) => string;
  statuses: InvestigationHypothesisStatus[];
}> = [
  {statuses: ['supported'], label: count => tn('%s supported', '%s supported', count)},
  {statuses: ['accepted'], label: count => tn('%s accepted', '%s accepted', count)},
  {
    statuses: ['inconclusive'],
    label: count => tn('%s inconclusive', '%s inconclusive', count),
  },
  {statuses: ['refuted'], label: count => tn('%s refuted', '%s refuted', count)},
  {statuses: ['rejected'], label: count => tn('%s rejected', '%s rejected', count)},
  {statuses: ['failed'], label: count => tn('%s failed', '%s failed', count)},
  {statuses: ['cancelled'], label: count => tn('%s cancelled', '%s cancelled', count)},
  {
    statuses: ['pending', 'investigating'],
    label: count => tn('%s investigating', '%s investigating', count),
  },
];

/**
 * Counts verdicts for the panel header, e.g. "1 supported • 2 refuted".
 * Statuses missing from `TALLY_ORDER` are counted under their own name.
 */
function getHypothesisTally(hypotheses: InvestigationHypothesis[]): string | null {
  if (hypotheses.length === 0) {
    return null;
  }
  const counts = new Map<InvestigationHypothesisStatus, number>();
  for (const {effectiveStatus} of hypotheses) {
    counts.set(effectiveStatus, (counts.get(effectiveStatus) ?? 0) + 1);
  }
  const known = new Set(TALLY_ORDER.flatMap(entry => entry.statuses));
  const parts = TALLY_ORDER.flatMap(({label, statuses}) => {
    const count = statuses.reduce(
      (total, status) => total + (counts.get(status) ?? 0),
      0
    );
    return count > 0 ? [label(count)] : [];
  });
  for (const [status, count] of counts) {
    if (!known.has(status)) {
      parts.push(`${count} ${humanize(status).toLowerCase()}`);
    }
  }
  // Only the parts are translated; the bullet is punctuation.
  return parts.join(' • ');
}
