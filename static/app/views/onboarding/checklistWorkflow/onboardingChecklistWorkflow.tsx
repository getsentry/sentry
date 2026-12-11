import {Stack} from '@sentry/scraps/layout';
import {Heading} from '@sentry/scraps/text';

import {t} from 'sentry/locale';

export function OnboardingChecklistWorkflow() {
  return (
    <Stack as="main" flexGrow={1} align="center" justify="center" padding="3xl">
      <Heading as="h1">{t('Onboarding checklist')}</Heading>
    </Stack>
  );
}
