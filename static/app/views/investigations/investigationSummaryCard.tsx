import {Stack} from '@sentry/scraps/layout';
import {Heading, Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';

import {formatInvestigationSummary} from './sentence';

type InvestigationSummaryCardProps = {
  summary: string | null;
  summaryDescription: string | null;
  className?: string;
  id?: string;
};

/**
 * The investigation's conclusion: the summary as the first sentence, followed
 * by the description, in one paragraph.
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

  const paragraph = formatInvestigationSummary(summary, summaryDescription);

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
      <Text as="p" size="md" density="comfortable" tabular>
        {paragraph}
      </Text>
    </Stack>
  );
}
