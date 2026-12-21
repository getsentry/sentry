import {createContext, useContext, useState} from 'react';
import type {ReactNode} from 'react';
import {z} from 'zod';

import {
  defaultFormOptions,
  setFieldErrors,
  useScrapsForm,
  useStore,
} from '@sentry/scraps/form';

import type {Automation} from 'sentry/types/workflowEngine/automations';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {requestErrorToFieldErrors} from 'sentry/utils/requestError/requestErrorToFieldErrors';
import type {AutomationFormData} from 'sentry/views/automations/components/automationFormData';

const automationFormSchema = z.object({
  allProjects: z.boolean(),
  detectorIds: z.array(z.string()),
  enabled: z.boolean(),
  environment: z.string().nullable(),
  frequency: z.number().nullable(),
  name: z.string(),
  projectIds: z.array(z.string()),
  specificMonitors: z.boolean(),
}) satisfies z.ZodType<AutomationFormData>;

export function useAutomationForm({
  defaultValues,
  submit,
}: {
  defaultValues: AutomationFormData;
  submit: (values: AutomationFormData) => Promise<void>;
}) {
  return useScrapsForm({
    ...defaultFormOptions,
    defaultValues,
    validators: {onDynamic: automationFormSchema},
    onSubmit: async ({value, formApi}) => {
      try {
        await submit(value);
      } catch (error) {
        // The mutation hooks toast the error; map field errors onto the form.
        if (error instanceof RequestError) {
          setFieldErrors(formApi, requestErrorToFieldErrors(error, formApi.state.values));
        }
      }
    },
  });
}

export type AutomationForm = ReturnType<typeof useAutomationForm>;

interface AutomationFormContextValue {
  form: AutomationForm;
  hasSetAutomationName: boolean;
  setHasSetAutomationName: (value: boolean) => void;
  automation?: Automation;
}

const AutomationFormContext = createContext<AutomationFormContextValue | undefined>(
  undefined
);

interface AutomationFormProviderProps {
  children: ReactNode;
  form: AutomationForm;
  automation?: Automation;
  initialHasSetAutomationName?: boolean;
}

export function AutomationFormProvider({
  children,
  form,
  automation,
  initialHasSetAutomationName = false,
}: AutomationFormProviderProps) {
  const [hasSetAutomationName, setHasSetAutomationName] = useState(
    initialHasSetAutomationName
  );

  return (
    <AutomationFormContext.Provider
      value={{form, hasSetAutomationName, setHasSetAutomationName, automation}}
    >
      <form.AppForm form={form}>{children}</form.AppForm>
    </AutomationFormContext.Provider>
  );
}

export function useAutomationFormContext(): AutomationFormContextValue {
  const context = useContext(AutomationFormContext);
  if (context === undefined) {
    throw new Error(
      'useAutomationFormContext must be used within an AutomationFormProvider'
    );
  }
  return context;
}

export function useAutomationFormValue<Name extends keyof AutomationFormData>(
  name: Name
): AutomationFormData[Name] {
  const {form} = useAutomationFormContext();
  return useStore(form.store, state => state.values[name]);
}
