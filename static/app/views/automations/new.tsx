import {useCallback, useMemo, useState} from 'react';
import {useTheme} from '@emotion/react';
import * as Sentry from '@sentry/react';
import {useQueryClient} from '@tanstack/react-query';
import {Observer} from 'mobx-react-lite';
import {parseAsNativeArrayOf, parseAsString, useQueryState} from 'nuqs';

import {Button, LinkButton} from '@sentry/scraps/button';
import {Flex, Stack} from '@sentry/scraps/layout';
import {toast} from '@sentry/scraps/toast';

import {FormModel} from 'sentry/components/forms/model';
import type {OnSubmitCallback} from 'sentry/components/forms/types';
import * as Layout from 'sentry/components/layouts/thirds';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {FullHeightFormDeprecated} from 'sentry/components/workflowEngine/form/fullHeightForm';
import {useFormField} from 'sentry/components/workflowEngine/form/useFormField';
import {StickyFooter} from 'sentry/components/workflowEngine/ui/footer';
import {t} from 'sentry/locale';
import {trackAnalytics} from 'sentry/utils/analytics';
import {
  makeAutomationBasePathname,
  makeAutomationDetailsPathname,
} from 'sentry/utils/url/automationPathnames';
import {useNavigate} from 'sentry/utils/useNavigate';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useProjects} from 'sentry/utils/useProjects';

import {
  AutomationBuilderContext,
  useAutomationBuilderReducer,
} from './components/automationBuilderContext';
import {AutomationBuilderErrorContext} from './components/automationBuilderErrorContext';
import {
  getDraftBuilderState,
  useInitialAutomationDraft,
  useSyncAutomationDraft,
  type AutomationDraft,
} from './components/automationDraft';
import {AutomationFeedbackButton} from './components/automationFeedbackButton';
import {AutomationForm} from './components/automationForm';
import type {AutomationFormData} from './components/automationFormData';
import {
  getNewAutomationData,
  validateAutomationBuilderState,
} from './components/automationFormData';
import {EditableAutomationName} from './components/editableAutomationName';
import {getAutomationAnalyticsPayload} from './components/forms/common/getAutomationAnalyticsPayload';
import {AutomationFormProvider} from './components/forms/context';
import {useAutomationBuilderErrors} from './hooks/useAutomationBuilderErrors';
import {mapAutomationFormErrors} from './utils/mapAutomationFormErrors';
import {
  hasAllProjectsAutomationWriteAccess,
  hasAutomationWriteAccess,
} from './utils/permissions';
import {resolveDetectorIdsForProjects} from './utils/resolveDetectorIdsForProjects';
import {useCreateAutomation} from './hooks';

function AutomationDocumentTitle() {
  const title = useFormField('name');
  return (
    <SentryDocumentTitle title={title ? t('%s - New Alert', title) : t('New Alert')} />
  );
}

const INITIAL_FORM_DATA_DEFAULTS = {
  allProjects: false,
  name: '',
  environment: null,
  frequency: 0,
  enabled: true,
  projectIds: [],
  detectorIds: [],
};

function useInitialFormData(draft: AutomationDraft | null) {
  const organization = useOrganization();
  const {selection} = usePageFilters();
  const [connectedIds] = useQueryState(
    'connectedIds',
    parseAsNativeArrayOf(parseAsString)
  );
  const [projectId] = useQueryState('project', parseAsString);
  const {projects} = useProjects();
  const writableProjects = projects.filter(project =>
    hasAutomationWriteAccess({organization, project})
  );

  const defaults = {
    ...INITIAL_FORM_DATA_DEFAULTS,
    environment: draft?.environment ?? null,
    frequency: draft?.frequency ?? INITIAL_FORM_DATA_DEFAULTS.frequency,
  };

  // If URL params or a draft are passed, use them
  const detectorIds = draft?.detectorIds?.length ? draft.detectorIds : connectedIds;
  if (detectorIds.length > 0) {
    return {...defaults, detectorIds};
  }
  if (draft?.allProjects && hasAllProjectsAutomationWriteAccess(organization)) {
    return {...defaults, allProjects: true};
  }
  // Anyone can share these links, so their projects still need write access.
  const requestedProjectIds = [...(draft?.projectIds ?? []), projectId];
  const urlProjectIds = writableProjects
    .filter(project => requestedProjectIds.includes(project.id))
    .map(project => project.id);
  if (urlProjectIds.length > 0) {
    return {...defaults, projectIds: urlProjectIds};
  }

  // If any specific projects are selected, use the first one
  const initialSelectedProject = writableProjects.find(project =>
    selection.projects.includes(Number(project.id))
  );
  if (initialSelectedProject) {
    return {...defaults, projectIds: [initialSelectedProject.id]};
  }

  // Otherwise use the first project where the user can create an alert.
  const sortedUserProjects = writableProjects.toSorted(
    (a, b) =>
      Number(b.isMember) - Number(a.isMember) ||
      Number(b.isBookmarked) - Number(a.isBookmarked)
  );
  const firstUserProject = sortedUserProjects[0];
  return {...defaults, projectIds: firstUserProject ? [firstUserProject.id] : []};
}

export default function AutomationNewSettings() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const organization = useOrganization();
  const model = useMemo(() => new FormModel(), []);
  const draft = useInitialAutomationDraft();
  const [initialBuilderState] = useState(() => getDraftBuilderState(draft));
  const {state, actions} = useAutomationBuilderReducer(initialBuilderState);
  const syncDraftToUrl = useSyncAutomationDraft(model, state);
  const theme = useTheme();
  const maxWidth = theme.breakpoints.lg;
  const initialData = useInitialFormData(draft);

  const {
    errors: automationBuilderErrors,
    setErrors: setAutomationBuilderErrors,
    removeError,
  } = useAutomationBuilderErrors();

  const {mutateAsync: createAutomation, error} = useCreateAutomation({
    suppressErrorMessage: true,
  });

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
    () => ({state, actions, showTriggerLogicTypeSelector: false}),
    [state, actions]
  );

  const handleSubmit = useCallback<OnSubmitCallback>(
    async (data, onSubmitSuccess, onSubmitError, _event, formModel) => {
      const automationFormData = data as AutomationFormData;
      const errors = validateAutomationBuilderState(state, automationFormData);
      setAutomationBuilderErrors(errors);

      if (Object.keys(errors).length > 0) {
        const analyticsPayload = getAutomationAnalyticsPayload(
          getNewAutomationData({data: automationFormData, state})
        );
        Sentry.logger.warn('Create alert form validation failed', {
          errors,
          details: analyticsPayload,
        });
        trackAnalytics('automation.created', {
          organization,
          ...analyticsPayload,
          source: 'full',
          success: false,
        });
        return;
      }

      formModel.setFormSaving();

      const formData = await resolveDetectorIdsForProjects({
        formData: automationFormData,
        onSubmitError,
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
        const automation = await createAutomation(newAutomationData);
        onSubmitSuccess(formModel.getData());
        toast.success(t('Alert created'));
        trackAnalytics('automation.created', {
          organization,
          ...analyticsPayload,
          source: 'full',
          success: true,
        });
        navigate(makeAutomationDetailsPathname(organization.slug, automation.id));
      } catch (err) {
        onSubmitError(err);
        Sentry.logger.warn('Create alert request failure', {
          error: err,
          details: analyticsPayload,
        });
        trackAnalytics('automation.created', {
          organization,
          ...analyticsPayload,
          source: 'full',
          success: false,
        });
      }
    },
    [
      state,
      setAutomationBuilderErrors,
      organization,
      queryClient,
      createAutomation,
      navigate,
    ]
  );

  return (
    <FullHeightFormDeprecated
      hideFooter
      initialData={initialData}
      onSubmit={handleSubmit}
      model={model}
      onFieldChange={syncDraftToUrl}
      mapFormErrors={mapAutomationFormErrors}
    >
      <AutomationFormProvider>
        <AutomationDocumentTitle />
        <Stack flex={1}>
          <EditableAutomationName />
          <AutomationFeedbackButton />
          <Layout.Body maxWidth={maxWidth}>
            <Layout.Main width="full">
              <AutomationBuilderErrorContext.Provider value={errorContextValue}>
                <AutomationBuilderContext.Provider value={builderContextValue}>
                  <AutomationForm model={model} />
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
            <LinkButton
              variant="secondary"
              to={makeAutomationBasePathname(organization.slug)}
            >
              {t('Cancel')}
            </LinkButton>
            <Observer>
              {() => (
                <Button variant="primary" type="submit" busy={model.isSaving}>
                  {t('Create Alert')}
                </Button>
              )}
            </Observer>
          </Flex>
        </StickyFooter>
      </AutomationFormProvider>
    </FullHeightFormDeprecated>
  );
}
