import {Badge} from '@sentry/scraps/badge';
import {Button} from '@sentry/scraps/button';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Heading, Text} from '@sentry/scraps/text';

import {Collapsible} from 'sentry/components/collapsible';
import {t, tn} from 'sentry/locale';
import type {LinkedInvestigation} from 'sentry/types/group';
import {
  ensureSentenceEnd,
  formatInvestigationSummary,
} from 'sentry/views/investigations/sentence';
import {
  getQueuedContent,
  getRunningCopy,
} from 'sentry/views/investigations/statusBlock/getSeerStatusBlock';

export function InvestigationNotebookPreview({
  investigation,
}: {
  investigation: LinkedInvestigation;
}) {
  const {summary, summaryDescription, suggestedActions = []} = investigation;
  const findings = formatInvestigationSummary(summary, summaryDescription);
  const progress = getInvestigationPreviewProgress(investigation);
  if (!findings && suggestedActions.length === 0 && !progress) {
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
      {progress ? (
        <Flex align="center" justify="between" gap="md">
          <Heading as="h2" size="md">
            {progress.title}
          </Heading>
          <Badge variant="info">
            <Text bold={false} variant="inherit">
              {progress.statusLabel}
            </Text>
          </Badge>
        </Flex>
      ) : (
        !findings && (
          <Heading as="h2" size="md">
            {t('Investigation details')}
          </Heading>
        )
      )}
      {findings && (
        <Text as="p" size="md" density="comfortable" wordBreak="break-word">
          {findings}
        </Text>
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

function getInvestigationPreviewProgress({runStatus, runPhase}: LinkedInvestigation) {
  if (runStatus === 'pending') {
    return getQueuedContent();
  }
  if (runStatus === 'running' || runStatus === 'processing') {
    return getRunningCopy({phase: runPhase ?? 'workflow', hypotheses: []});
  }
  return null;
}
