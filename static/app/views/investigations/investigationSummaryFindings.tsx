import {Fragment} from 'react';

import {Container, Grid, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {
  ensureSentenceEnd,
  formatInvestigationSummary,
  parseSummaryFacts,
} from './sentence';

type InvestigationSummaryFindingsProps = {
  summary?: string | null;
  summaryDescription?: string | null;
};

/**
 * The summary sentence in bold, then the description's labeled facts as a
 * label/value list. Older descriptions without labels stay one paragraph.
 */
export function InvestigationSummaryFindings({
  summary,
  summaryDescription,
}: InvestigationSummaryFindingsProps) {
  const facts = parseSummaryFacts(summaryDescription);
  if (!facts) {
    const paragraph = formatInvestigationSummary(summary, summaryDescription);
    if (!paragraph) {
      return null;
    }
    return (
      <Text as="p" size="md" density="comfortable" wordBreak="break-word">
        {paragraph}
      </Text>
    );
  }

  return (
    <Stack gap="md">
      {summary?.trim() && (
        <Text as="p" size="md" bold density="comfortable" wordBreak="break-word">
          {ensureSentenceEnd(summary)}
        </Text>
      )}
      <Grid as="dl" columns={{zero: '1fr', xs: 'max-content 1fr'}} gap="sm xl" margin="0">
        {facts.map(({label, text}) => (
          <Fragment key={`${label}:${text}`}>
            <Container>
              {props => (
                <dt {...props}>
                  <Text size="md" variant="muted">
                    {label}
                  </Text>
                </dt>
              )}
            </Container>
            <Container margin="0">
              {props => (
                <dd {...props}>
                  <Text size="md" density="comfortable" wordBreak="break-word">
                    {text}
                  </Text>
                </dd>
              )}
            </Container>
          </Fragment>
        ))}
      </Grid>
    </Stack>
  );
}
