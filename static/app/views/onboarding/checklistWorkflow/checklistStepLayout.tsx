import type {ReactNode} from 'react';

import {Button} from '@sentry/scraps/button';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Heading, Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';

import {
  useChecklistSelections,
  useChecklistStep,
  type ChecklistStepId,
} from './checklistContext';
import {DumpDisclosure} from './checklistDebug';

export function getStepTitle(step: ChecklistStepId): string {
  switch (step) {
    case 'scm-provider':
      return t('Source control provider');
    case 'repo':
      return t('Repository');
    case 'framework':
      return t('Framework');
    case 'products':
      return t('Products');
    case 'install':
      return t('Install');
    default:
      return step;
  }
}

/**
 * Frames whichever step is current: its number and title, the step itself, a
 * way back, and the picks made so far.
 */
export function ChecklistStepLayout({children}: {children: ReactNode}) {
  const {step, stepNumber, stepCount, canGoBack, goBack} = useChecklistStep();
  const {selections} = useChecklistSelections();
  const title = getStepTitle(step);

  return (
    <Stack as="main" gap="2xl" padding="3xl" maxWidth="960px">
      <Heading as="h1">{t('Onboarding checklist')}</Heading>
      <Stack as="section" gap="md" aria-label={title}>
        <Text variant="muted">{t('Step %s of %s', stepNumber, stepCount)}</Text>
        <Heading as="h2">{title}</Heading>
        {children}
      </Stack>
      {canGoBack ? (
        <Flex>
          <Button size="sm" onClick={goBack}>
            {t('Back')}
          </Button>
        </Flex>
      ) : null}
      <DumpDisclosure title={t('Selections')} value={selections} />
    </Stack>
  );
}
