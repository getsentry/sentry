import {createContext, useContext} from 'react';

import {useFormField} from 'sentry/components/workflowEngine/form/useFormField';

interface AutomationFormValues {
  detectorIds?: string[];
  projectIds?: string[];
}

/**
 * Supplies the automation form's project and monitor ids to the automation
 * builder, so builder components can read them without the legacy `FormContext`.
 */
export const AutomationFormValuesContext = createContext<AutomationFormValues>({});

/**
 * Project ids selected in the automation form.
 *
 * Falls back to the legacy `FormContext` when no value is provided. Remove the
 * fallback once all automation forms have migrated to the new form system.
 */
export function useAutomationFormProjectIds(): string[] | undefined {
  const {projectIds} = useContext(AutomationFormValuesContext);
  const legacyProjectIds = useFormField<string[]>('projectIds');
  return projectIds ?? legacyProjectIds;
}

/**
 * Monitor (detector) ids connected in the automation form.
 *
 * Falls back to the legacy `FormContext` when no value is provided. Remove the
 * fallback once all automation forms have migrated to the new form system.
 */
export function useAutomationFormDetectorIds(): string[] | undefined {
  const {detectorIds} = useContext(AutomationFormValuesContext);
  const legacyDetectorIds = useFormField<string[]>('detectorIds');
  return detectorIds ?? legacyDetectorIds;
}
