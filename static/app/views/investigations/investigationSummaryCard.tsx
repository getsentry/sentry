import {Stack} from '@sentry/scraps/layout';
import {Heading} from '@sentry/scraps/text';

import {t} from 'sentry/locale';

import {InvestigationSummaryFindings} from './investigationSummaryFindings';

type InvestigationSummaryCardProps = {
  summary: string | null;
  summaryDescription: string | null;
  className?: string;
  id?: string;
};

/**
 * The investigation's conclusion: the summary sentence, followed by the
 * description's labeled facts.
 */
export function InvestigationSummaryCard({
  className,
  id,
  summary,
  summaryDescription,
}: InvestigationSummaryCardProps) {
  if (!summary || !summaryDescription) {
    return null;
  }

  return (
    <Stack
      as="section"
      id={id}
      className={className}
      gap="lg"
      data-test-id="investigation-summary"
    >
      <Heading as="h2" size="lg">
        {t('Summary')}
      </Heading>
      <InvestigationSummaryFindings
        summary={summary}
        summaryDescription={summaryDescription}
      />
    </Stack>
  );
}
