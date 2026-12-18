import {t} from 'sentry/locale';
import {ChecklistStep} from 'sentry/views/onboarding/checklistWorkflow/checklistLayout';

import {ChecklistDocs} from './checklistDocs';

export function VerifyStep() {
  return (
    <ChecklistStep title={t('Send your first event')}>
      <ChecklistDocs part="verify" />
    </ChecklistStep>
  );
}
