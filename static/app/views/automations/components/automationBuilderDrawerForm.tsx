import * as Sentry from '@sentry/react';
import {useQueryClient} from '@tanstack/react-query';
import {z} from 'zod';

import {Alert} from '@sentry/scraps/alert';
import {Button} from '@sentry/scraps/button';
import {DrawerBody, DrawerHeader} from '@sentry/scraps/drawer';
import {Flex, Stack} from '@sentry/scraps/layout';
import {toast} from '@sentry/scraps/toast';

import {t} from 'sentry/locale';
import {trackAnalytics} from 'sentry/utils/analytics';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useCreateAutomation} from 'sentry/views/automations/hooks';
import {useAutomationBuilderErrors} from 'sentry/views/automations/hooks/useAutomationBuilderErrors';
import {resolveDetectorIdsForProjects} from 'sentry/views/automations/utils/resolveDetectorIdsForProjects';

import {ActionThrottleSelectField} from './forms/actionThrottleSelectField';
import {getAutomationAnalyticsPayload} from './forms/common/getAutomationAnalyticsPayload';
import {
  AutomationFormProvider,
  useAutomationForm,
  useAutomationFormContext,
} from './forms/context';
import {useSetAutomaticAutomationName} from './forms/useSetAutomaticAutomationName';
import {AutomationBuilder} from './automationBuilder';
import {
  AutomationBuilderContext,
  useAutomationBuilderReducer,
} from './automationBuilderContext';
import {AutomationBuilderErrorContext} from './automationBuilderErrorContext';
import type {AutomationFormData} from './automationFormData';
import {getNewAutomationData, validateAutomationBuilderState} from './automationFormData';

const DEFAULT_INITIAL_DATA: AutomationFormData = {
  allProjects: false,
  detectorIds: [],
  enabled: true,
  environment: null,
  frequency: 0,
  name: '',
  projectIds: [],
  specificMonitors: false,
};

interface AutomationBuilderDrawerProps {
  closeDrawer: () => void;
  initialData?: Partial<{
    detectorIds: string[];
    frequency: number;
    name: string;
    projectIds: string[];
  }>;
  onSuccess?: (automationId: string) => void;
}

function FormBody({closeDrawer}: {closeDrawer: () => void}) {
  useSetAutomaticAutomationName();
  const {form, setHasSetAutomationName} = useAutomationFormContext();

  return (
    <DrawerBody>
      <Stack direction="column" gap="xl">
        <Alert variant="info">
          {t('This alert will only trigger on issues created by this monitor.')}
        </Alert>
        <Stack gap="lg">
          <Stack gap="md">
            <AutomationBuilder />
          </Stack>
          <ActionThrottleSelectField />
        </Stack>
        <form.AppField
          name="name"
          validators={{onDynamic: z.string().min(1, t('Alert name is required'))}}
        >
          {field => (
            <field.Layout.Stack label={t('Alert Name')} required>
              <field.Input
                value={field.state.value}
                onChange={field.handleChange}
                onKeyDown={() => setHasSetAutomationName(true)}
                placeholder={t('Notify via Email')}
              />
            </field.Layout.Stack>
          )}
        </form.AppField>
        <Flex justify="end" gap="md">
          <Button onClick={closeDrawer}>{t('Cancel')}</Button>
          <form.SubmitButton>{t('Create Alert')}</form.SubmitButton>
        </Flex>
      </Stack>
    </DrawerBody>
  );
}

/**
 * A miminal form for creating a new automation, meant to be rendered in a drawer.
 */
export function AutomationBuilderDrawerForm({
  onSuccess,
  closeDrawer,
  initialData,
}: AutomationBuilderDrawerProps) {
  const organization = useOrganization();
  const {state, actions} = useAutomationBuilderReducer();
  const queryClient = useQueryClient();

  const {
    errors: automationBuilderErrors,
    setErrors: setAutomationBuilderErrors,
    removeError,
  } = useAutomationBuilderErrors();

  const {mutateAsync: createAutomation, error} = useCreateAutomation();

  const form = useAutomationForm({
    defaultValues: {...DEFAULT_INITIAL_DATA, ...initialData},
    submit: async data => {
      const errors = validateAutomationBuilderState(state, data, {
        validateConnectedMonitors: false,
      });
      setAutomationBuilderErrors(errors);

      if (Object.keys(errors).length > 0) {
        trackAnalytics('automation.created', {
          organization,
          ...getAutomationAnalyticsPayload(getNewAutomationData({data, state})),
          source: 'drawer',
          success: false,
        });
        return;
      }

      const formData = await resolveDetectorIdsForProjects({
        formData: data,
        organization,
        projectIds: data.projectIds,
        queryClient,
      });
      if (!formData) {
        return;
      }
      const newAutomationData = getNewAutomationData({data: formData, state});
      const analyticsPayload = getAutomationAnalyticsPayload(newAutomationData);

      try {
        toast.loading(t('Creating Alert...'));
        const automation = await createAutomation(newAutomationData);
        trackAnalytics('automation.created', {
          organization,
          ...analyticsPayload,
          source: 'drawer',
          success: true,
        });
        onSuccess?.(automation.id);
        toast.success(t('Alert created'));
      } catch (err) {
        Sentry.logger.warn('Create alert request failure (drawer)', {
          error: err,
          details: analyticsPayload,
        });
        trackAnalytics('automation.created', {
          organization,
          ...analyticsPayload,
          source: 'drawer',
          success: false,
        });
        throw err;
      }
    },
  });

  return (
    <AutomationFormProvider form={form}>
      <DrawerHeader hideBar />
      <AutomationBuilderErrorContext.Provider
        value={{
          errors: automationBuilderErrors,
          setErrors: setAutomationBuilderErrors,
          removeError,
          mutationErrors: error?.responseJSON,
        }}
      >
        <AutomationBuilderContext.Provider
          value={{state, actions, showTriggerLogicTypeSelector: false}}
        >
          <FormBody closeDrawer={closeDrawer} />
        </AutomationBuilderContext.Provider>
      </AutomationBuilderErrorContext.Provider>
    </AutomationFormProvider>
  );
}
