import {useMemo, useState} from 'react';
import {useNavigate} from 'react-router';
import {useTheme} from '@emotion/react';
import * as Sentry from '@sentry/react';
import {useQueryClient} from '@tanstack/react-query';

import {LinkButton} from '@sentry/scraps/button';
import {Flex, Stack} from '@sentry/scraps/layout';
import {toast} from '@sentry/scraps/toast';

import * as Layout from 'sentry/components/layouts/thirds';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {FullHeightForm} from 'sentry/components/workflowEngine/form/fullHeightForm';
import {StickyFooter} from 'sentry/components/workflowEngine/ui/footer';
import {t} from 'sentry/locale';
import {trackAnalytics} from 'sentry/utils/analytics';
import {
  makeAutomationBasePathname,
  makeAutomationDetailsPathname,
} from 'sentry/utils/url/automationPathnames';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useProjects} from 'sentry/utils/useProjects';

import {AutomationBuilderContext} from './components/automationBuilderContext';
import {AutomationBuilderErrorContext} from './components/automationBuilderErrorContext';
import {AutomationDraftSync, useAutomationDraft} from './components/automationDraft';
import {AutomationFeedbackButton} from './components/automationFeedbackButton';
import {AutomationForm} from './components/automationForm';
import type {AutomationFormData} from './components/automationFormData';
import {
  getNewAutomationData,
  validateAutomationBuilderState,
} from './components/automationFormData';
import {EditableAutomationName} from './components/editableAutomationName';
import {getAutomationAnalyticsPayload} from './components/forms/common/getAutomationAnalyticsPayload';
import {
  AutomationFormProvider,
  useAutomationForm,
  useAutomationFormValue,
} from './components/forms/context';
import {useAutomationBuilderErrors} from './hooks/useAutomationBuilderErrors';
import {
  hasAllProjectsAutomationWriteAccess,
  hasAutomationWriteAccess,
} from './utils/permissions';
import {resolveDetectorIdsForProjects} from './utils/resolveDetectorIdsForProjects';
import type {AutomationDraftParams} from './automationDraftParams';
import {useCreateAutomation} from './hooks';

function AutomationDocumentTitle() {
  const title = useAutomationFormValue('name');
  return (
    <SentryDocumentTitle title={title ? t('%s - New Alert', title) : t('New Alert')} />
  );
}

function useInitialFormData({
  draft,
  connectedIds,
  project: projectId,
}: AutomationDraftParams): AutomationFormData {
  const organization = useOrganization();
  const {selection} = usePageFilters();
  const {projects} = useProjects();
  const writableProjects = projects.filter(project =>
    hasAutomationWriteAccess({organization, project})
  );

  const defaults: AutomationFormData = {
    allProjects: false,
    detectorIds: [],
    enabled: true,
    projectIds: [],
    name: draft?.name ?? '',
    environment: draft?.environment ?? null,
    frequency: draft?.frequency ?? 0,
    specificMonitors: false,
  };

  // A saved source supersedes the original link, even after clearing its selection.
  if (draft?.allProjects && hasAllProjectsAutomationWriteAccess(organization)) {
    return {...defaults, allProjects: true};
  }
  if (draft?.specificMonitors) {
    return {...defaults, specificMonitors: true, detectorIds: draft.detectorIds ?? []};
  }
  if (draft?.detectorIds?.length && !draft.projectIds?.length) {
    return {...defaults, detectorIds: draft.detectorIds};
  }
  if (draft?.projectIds || draft?.detectorIds || draft?.allProjects) {
    const requested = new Set(draft.projectIds);
    const projectIds = writableProjects
      .filter(project => requested.has(project.id))
      .map(project => project.id);
    return {...defaults, projectIds};
  }

  if (connectedIds.length > 0) {
    return {...defaults, detectorIds: connectedIds};
  }
  if (projectId && writableProjects.some(project => project.id === projectId)) {
    return {...defaults, projectIds: [projectId]};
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
  const {initialParams, state, actions} = useAutomationDraft();
  const theme = useTheme();
  const maxWidth = theme.breakpoints.lg;
  // Seed the form once, like the draft, so later store updates never replace edits.
  const [initialData] = useState(useInitialFormData(initialParams));

  const {
    errors: automationBuilderErrors,
    setErrors: setAutomationBuilderErrors,
    removeError,
  } = useAutomationBuilderErrors();

  const {mutateAsync: createAutomation, error} = useCreateAutomation();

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

  const form = useAutomationForm({
    defaultValues: initialData,
    submit: async automationFormData => {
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
        const automation = await createAutomation(newAutomationData);
        toast.success(t('Alert created'));
        trackAnalytics('automation.created', {
          organization,
          ...analyticsPayload,
          source: 'full',
          success: true,
        });
        navigate(makeAutomationDetailsPathname(organization.slug, automation.id));
      } catch (err) {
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
        throw err;
      }
    },
  });

  return (
    <FullHeightForm>
      <AutomationFormProvider
        form={form}
        initialHasSetAutomationName={initialParams.draft?.name !== undefined}
      >
        <AutomationDocumentTitle />
        <Stack flex={1}>
          <EditableAutomationName />
          <AutomationFeedbackButton />
          <Layout.Body maxWidth={maxWidth}>
            <Layout.Main width="full">
              <AutomationBuilderErrorContext.Provider value={errorContextValue}>
                <AutomationBuilderContext.Provider value={builderContextValue}>
                  <AutomationDraftSync />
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
            <LinkButton
              variant="secondary"
              to={makeAutomationBasePathname(organization.slug)}
            >
              {t('Cancel')}
            </LinkButton>
            <form.SubmitButton>{t('Create Alert')}</form.SubmitButton>
          </Flex>
        </StickyFooter>
      </AutomationFormProvider>
    </FullHeightForm>
  );
}
