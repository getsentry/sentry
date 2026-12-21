import {useMemo, useState} from 'react';
import {useNavigate} from 'react-router';
import {useTheme} from '@emotion/react';
import * as Sentry from '@sentry/react';
import {useQueryClient} from '@tanstack/react-query';

import {useStore} from '@sentry/scraps/form';
import {Flex, Stack} from '@sentry/scraps/layout';
import {toast} from '@sentry/scraps/toast';

import * as Layout from 'sentry/components/layouts/thirds';
import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {FullHeightForm} from 'sentry/components/workflowEngine/form/fullHeightForm';
import {StickyFooter} from 'sentry/components/workflowEngine/ui/footer';
import {t} from 'sentry/locale';
import type {Automation} from 'sentry/types/workflowEngine/automations';
import {
  DataConditionGroupLogicType,
  DataConditionType,
  type DataConditionGroup,
} from 'sentry/types/workflowEngine/dataConditions';
import {trackAnalytics} from 'sentry/utils/analytics';
import {makeAutomationDetailsPathname} from 'sentry/utils/url/automationPathnames';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useParams} from 'sentry/utils/useParams';
import {useLLMContext} from 'sentry/views/seerExplorer/contexts/llmContext';
import {registerLLMContext} from 'sentry/views/seerExplorer/contexts/registerLLMContext';

import type {AutomationBuilderState} from './components/automationBuilderContext';
import {
  createCondition,
  AutomationBuilderContext,
  useAutomationBuilderReducer,
} from './components/automationBuilderContext';
import {AutomationBuilderErrorContext} from './components/automationBuilderErrorContext';
import {AutomationFeedbackButton} from './components/automationFeedbackButton';
import {AutomationForm} from './components/automationForm';
import {
  assignSubfilterIds,
  getAutomationFormData,
  getNewAutomationData,
  validateAutomationBuilderState,
} from './components/automationFormData';
import {EditableAutomationName} from './components/editableAutomationName';
import {EditAutomationActions} from './components/editAutomationActions';
import {getAutomationAnalyticsPayload} from './components/forms/common/getAutomationAnalyticsPayload';
import {
  AutomationFormProvider,
  useAutomationForm,
  useAutomationFormContext,
  useAutomationFormValue,
} from './components/forms/context';
import {useAutomationBuilderErrors} from './hooks/useAutomationBuilderErrors';
import {dataConditionGroupToLLMContext} from './utils/automationLLMContext';
import {resolveDetectorIdsForProjects} from './utils/resolveDetectorIdsForProjects';
import {useAutomationQuery, useUpdateAutomation} from './hooks';

function AutomationDocumentTitle() {
  const title = useAutomationFormValue('name');
  return <SentryDocumentTitle title={title || t('Edit Alert')} />;
}

const CONTEXT_HINT =
  'Sentry alert edit page. These are the live builder values, which may differ from the saved ' +
  'alert — the user is mid-edit and has not submitted. Answer questions about the alert from ' +
  'these values, not from a fetched copy. triggers is the condition group that starts the alert; ' +
  'actionFilters are the groups that gate each set of actions, and every action reports where it ' +
  'lands — targetDisplay is the resolved channel, team, or user name. validationErrors is empty ' +
  'until a submit fails validation.';

function AlertBuilderNodeInner({
  automationId,
  state,
  validationErrors,
}: {
  automationId: string;
  state: AutomationBuilderState;
  validationErrors: Record<string, any>;
}) {
  const {form} = useAutomationFormContext();
  const unsavedValues = useStore(form.store, formState => {
    const {name, environment, frequency, detectorIds, projectIds} = formState.values;
    return {name, environment, frequency, detectorIds, projectIds};
  });

  useLLMContext({
    // Outranks the page nodes beneath it, so an alert being edited wins.
    priority: 1,
    contextHint: CONTEXT_HINT,
    mode: 'editing',
    id: automationId,
    unsavedValues,
    // Read from the reducer, not the fetched alert: the builder seeds itself
    // from the saved copy and then diverges as the user edits.
    triggers: dataConditionGroupToLLMContext(state.triggers),
    actionFilters: state.actionFilters.map(dataConditionGroupToLLMContext),
    validationErrors,
  });

  return null;
}

/**
 * Reports the alert being edited. Renders nothing.
 *
 * Must render beneath `AutomationFormProvider`, which supplies the form.
 */
const AlertBuilderNode = registerLLMContext('alert-builder', AlertBuilderNodeInner);

export default function AutomationEdit() {
  const params = useParams<{automationId: string}>();

  const {
    data: automation,
    isPending,
    isError,
    refetch,
  } = useAutomationQuery(params.automationId);

  if (isPending) {
    return <LoadingIndicator />;
  }

  if (isError || !automation) {
    return <LoadingError onRetry={refetch} />;
  }

  return <AutomationEditForm automation={automation} />;
}

function AutomationEditForm({automation}: {automation: Automation}) {
  const navigate = useNavigate();
  const organization = useOrganization();
  const queryClient = useQueryClient();
  const theme = useTheme();
  const maxWidth = theme.breakpoints.lg;
  const [initialData] = useState(() => getAutomationFormData(automation));
  const initialState = useMemo(() => getInitialState(automation), [automation]);

  const {state, actions} = useAutomationBuilderReducer(initialState);

  const {
    errors: automationBuilderErrors,
    setErrors: setAutomationBuilderErrors,
    removeError,
  } = useAutomationBuilderErrors();

  const {mutateAsync: updateAutomation, error} = useUpdateAutomation();

  const errorContextValue = useMemo(
    () => ({
      errors: automationBuilderErrors,
      setErrors: setAutomationBuilderErrors,
      removeError,
      mutationErrors: error?.responseJSON,
    }),
    [automationBuilderErrors, setAutomationBuilderErrors, removeError, error]
  );

  const builderContextValue = useMemo(
    () => ({
      state,
      actions,
      showTriggerLogicTypeSelector:
        state.triggers.logicType === DataConditionGroupLogicType.ALL,
    }),
    [state, actions]
  );

  const form = useAutomationForm({
    defaultValues: initialData,
    submit: async automationFormData => {
      const errors = validateAutomationBuilderState(state, automationFormData);
      setAutomationBuilderErrors(errors);

      if (Object.keys(errors).length > 0) {
        const analyticsPayload = getAutomationAnalyticsPayload(
          getNewAutomationData({data: automationFormData, state})
        );
        Sentry.logger.warn('Edit alert form validation failed', {
          errors,
          details: analyticsPayload,
        });
        trackAnalytics('automation.updated', {
          organization,
          ...analyticsPayload,
          success: false,
        });
        return;
      }

      const formData = await resolveDetectorIdsForProjects({
        formData: automationFormData,
        organization,
        projectIds: automationFormData.projectIds,
        queryClient,
      });
      if (!formData) {
        return;
      }
      const newAutomationData = getNewAutomationData({data: formData, state});
      const analyticsPayload = getAutomationAnalyticsPayload(newAutomationData);

      try {
        const updatedAutomation = await updateAutomation({
          id: automation.id,
          ...newAutomationData,
        });
        toast.success(t('Alert updated'));
        trackAnalytics('automation.updated', {
          organization,
          ...analyticsPayload,
          success: true,
        });
        navigate(makeAutomationDetailsPathname(organization.slug, updatedAutomation.id));
      } catch (e) {
        Sentry.logger.warn('Edit alert request failure', {
          error: e,
          details: analyticsPayload,
        });
        trackAnalytics('automation.updated', {
          organization,
          ...analyticsPayload,
          success: false,
        });
        throw e;
      }
    },
  });

  return (
    <FullHeightForm>
      <AutomationFormProvider form={form} automation={automation}>
        <AlertBuilderNode
          automationId={automation.id}
          state={state}
          validationErrors={automationBuilderErrors}
        />
        <AutomationDocumentTitle />
        <Stack flex={1}>
          <EditableAutomationName />
          <AutomationFeedbackButton />
          <Layout.Body maxWidth={maxWidth}>
            <Layout.Main width="full">
              <AutomationBuilderErrorContext.Provider value={errorContextValue}>
                <AutomationBuilderContext.Provider value={builderContextValue}>
                  <AutomationForm />
                </AutomationBuilderContext.Provider>
              </AutomationBuilderErrorContext.Provider>
            </Layout.Main>
          </Layout.Body>
        </Stack>
        <StickyFooter>
          <Flex
            width="100%"
            maxWidth={`calc(${maxWidth} - ${theme.space.xl} - ${theme.space.xl})`}
            align="center"
            gap="md"
            justify="end"
          >
            <EditAutomationActions automation={automation} />
          </Flex>
        </StickyFooter>
      </AutomationFormProvider>
    </FullHeightForm>
  );
}

function getInitialState(automation: Automation): AutomationBuilderState {
  return {
    triggers: getInitialTriggers(automation.triggers),
    actionFilters: assignSubfilterIds(automation.actionFilters),
  };
}

function getInitialTriggers(triggers: DataConditionGroup | null): DataConditionGroup {
  if (!triggers) {
    return {
      id: 'when',
      logicType: DataConditionGroupLogicType.ANY_SHORT_CIRCUIT,
      conditions: [createCondition(DataConditionType.EVERY_EVENT)],
    };
  }

  if (triggers.conditions.length === 0) {
    return {...triggers, conditions: [createCondition(DataConditionType.EVERY_EVENT)]};
  }

  return triggers;
}
