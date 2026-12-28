import {Button} from '@sentry/scraps/button';
import {Stack} from '@sentry/scraps/layout';
import {Heading, Text} from '@sentry/scraps/text';

import {Collapsible} from 'sentry/components/collapsible';
import {t, tn} from 'sentry/locale';
import type {LinkedInvestigation} from 'sentry/types/group';
import {InvestigationSummaryFindings} from 'sentry/views/investigations/investigationSummaryFindings';
import {
  ensureSentenceEnd,
  formatInvestigationSummary,
} from 'sentry/views/investigations/sentence';

export function InvestigationNotebookPreview({
  investigation,
}: {
  investigation: LinkedInvestigation;
}) {
  const {summary, summaryDescription, suggestedActions = []} = investigation;
  const findings = formatInvestigationSummary(summary, summaryDescription);
  if (!findings && suggestedActions.length === 0) {
    return null;
  }

  return (
    <Stack
      as="section"
      aria-label={t('Investigation details')}
      marginTop="sm"
      padding="md"
      background="primary"
      borderColor="secondary"
      radius="md"
      gap="md"
    >
      {!findings && (
        <Heading as="h2" size="md">
          {t('Investigation details')}
        </Heading>
      )}
      {findings && (
        <InvestigationSummaryFindings
          summary={summary}
          summaryDescription={summaryDescription}
        />
      )}
      {suggestedActions.length > 0 && (
        <Stack align="start" gap="md">
          <Collapsible
            maxVisibleItems={0}
            expandButton={({onExpand}) => (
              <Button variant="link" size="zero" aria-expanded={false} onClick={onExpand}>
                {t('Show more')}
              </Button>
            )}
            collapseButton={({onCollapse}) => (
              <Button variant="link" size="zero" aria-expanded onClick={onCollapse}>
                {t('Show less')}
              </Button>
            )}
          >
            <Stack as="section" gap="md">
              <Heading as="h3" size="lg">
                {tn('Recommended action', 'Recommended actions', suggestedActions.length)}
              </Heading>
              {suggestedActions.map(action => (
                <Stack key={action.id} gap="xs">
                  <Text as="p" density="comfortable" wordBreak="break-word">
                    <Text bold>{ensureSentenceEnd(action.title)}</Text> {action.rationale}
                  </Text>
                  {action.impact && (
                    <Text as="p" size="sm" variant="muted">
                      {action.impact}
                    </Text>
                  )}
                </Stack>
              ))}
            </Stack>
          </Collapsible>
        </Stack>
      )}
    </Stack>
  );
}
