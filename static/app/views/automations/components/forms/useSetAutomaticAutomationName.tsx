import {useEffect} from 'react';

import {useAutomationBuilderContext} from 'sentry/views/automations/components/automationBuilderContext';

import {getAutomationName} from './automationNameUtils';
import {useAutomationFormContext} from './context';

/**
 * Hook to automatically set the automation name based on automation builder state.
 */
export function useSetAutomaticAutomationName() {
  const {form, hasSetAutomationName, automation} = useAutomationFormContext();
  const {state: builderState} = useAutomationBuilderContext();

  useEffect(() => {
    // Don't auto-generate name if we're editing an existing automation
    if (hasSetAutomationName || automation) {
      return;
    }

    const generatedName = getAutomationName(builderState);
    if (generatedName) {
      form.setFieldValue('name', generatedName);
    }
  }, [form, hasSetAutomationName, automation, builderState]);
}
