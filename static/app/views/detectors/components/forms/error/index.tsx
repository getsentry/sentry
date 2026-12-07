import {Fragment} from 'react';
import {Link} from 'react-router';
import {useTheme} from '@emotion/react';
import {z} from 'zod';

import {LinkButton} from '@sentry/scraps/button';
import {defaultFormOptions, useScrapsForm} from '@sentry/scraps/form';
import {Stack} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';
import {Text} from '@sentry/scraps/text';

import * as Layout from 'sentry/components/layouts/thirds';
import {LoadingError} from 'sentry/components/loadingError';
import {EditLayout} from 'sentry/components/workflowEngine/layout/edit';
import {Container} from 'sentry/components/workflowEngine/ui/container';
import {FormSection} from 'sentry/components/workflowEngine/ui/formSection';
import {t, tct} from 'sentry/locale';
import type {Project} from 'sentry/types/project';
import type {ErrorDetector} from 'sentry/types/workflowEngine/detectors';
import {useOrganization} from 'sentry/utils/useOrganization';
import {AutomationFeedbackButton} from 'sentry/views/automations/components/automationFeedbackButton';
import {AutomateSection} from 'sentry/views/detectors/components/forms/automateSection';
import {MonitorBuilderNode} from 'sentry/views/detectors/components/forms/common/monitorBuilderLLMContext';
import {useSubmitEditDetector} from 'sentry/views/detectors/hooks/useSubmitEditDetector';
import {
  makeMonitorBasePathname,
  makeMonitorDetailsPathname,
  makeMonitorTypePathname,
} from 'sentry/views/detectors/pathnames';
import {getDetectorTypeLabel} from 'sentry/views/detectors/utils/detectorTypeConfig';
import {getNoPermissionToEditMonitorTooltip} from 'sentry/views/detectors/utils/monitorAccessMessages';
import {useCanEditDetectorWorkflowConnections} from 'sentry/views/detectors/utils/useCanEditDetector';
import {TopBar} from 'sentry/views/navigation/topBar';

function StaticSections({project}: {project: Project}) {
  const organization = useOrganization();
  return (
    <Fragment>
      <Container>
        <FormSection title={t('Detect')}>
          <Text as="p">
            {tct(
              'An error issue will be created when a new issue group is detected. [link:Manage Grouping Rules]',
              {
                link: (
                  <Link
                    to={`/settings/${organization.slug}/projects/${project.slug}/issue-grouping/`}
                  />
                ),
              }
            )}
          </Text>
        </FormSection>
      </Container>
      <Container>
        <FormSection title={t('Assign')}>
          <Text as="p">
            {tct(
              'Sentry will attempt to automatically assign new issues based on [link:Ownership Rules].',
              {
                link: (
                  <Link
                    to={`/settings/${organization.slug}/projects/${project.slug}/ownership/`}
                  />
                ),
              }
            )}
          </Text>
        </FormSection>
      </Container>
      <Container>
        <FormSection title={t('Prioritize')}>
          <Text as="p">
            {tct(
              'New error issues are prioritized based on log level. [link:Learn more about Issue Priority]',
              {
                link: (
                  <ExternalLink href="https://docs.sentry.io/product/issues/issue-priority/" />
                ),
              }
            )}
          </Text>
        </FormSection>
      </Container>
      <Container>
        <FormSection title={t('Resolve')}>
          <Text as="p">
            {tct(
              'Issues may be automatically resolved based on [link:Auto Resolve Settings].',
              {
                link: (
                  <Link
                    to={`/settings/${organization.slug}/projects/${project.slug}/#resolveAge`}
                  />
                ),
              }
            )}
          </Text>
        </FormSection>
      </Container>
    </Fragment>
  );
}

export function NewErrorDetectorForm() {
  return (
    <Stack flex={1}>
      <Layout.Body>
        <Layout.Main width="full">
          <LoadingError message={t('Error detectors cannot be created')} />
        </Layout.Main>
      </Layout.Body>
    </Stack>
  );
}

export function EditExistingErrorDetectorForm({
  detector,
  project,
}: {
  detector: ErrorDetector;
  project: Project;
}) {
  const organization = useOrganization();
  const theme = useTheme();
  const maxWidth = theme.breakpoints.xl;
  const submitEditDetector = useSubmitEditDetector();

  const canEditWorkflowConnections = useCanEditDetectorWorkflowConnections({
    projectId: detector.projectId,
  });

  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues: {workflowIds: detector.workflowIds},
    validators: {onDynamic: z.object({workflowIds: z.array(z.string())})},
    onSubmit: async ({value}) => {
      await submitEditDetector({
        detectorId: detector.id,
        type: 'error' as const,
        name: detector.name,
        owner: detector.owner ? `${detector.owner.type}:${detector.owner.id}` : '',
        projectId: detector.projectId,
        workflowIds: value.workflowIds,
      });
    },
  });

  return (
    <EditLayout>
      <form.AppForm form={form}>
        <TopBar.Slot
          name="breadcrumbs"
          title={{type: 'page-title', label: detector.name}}
          items={[
            {
              type: 'link',
              label: t('Monitors'),
              to: makeMonitorBasePathname(organization.slug),
            },
            {
              type: 'link',
              label: getDetectorTypeLabel(detector.type),
              to: makeMonitorTypePathname(organization.slug, detector.type),
            },
          ]}
        />
        <AutomationFeedbackButton />

        <form.Subscribe selector={state => state.values.workflowIds}>
          {workflowIds => (
            // Error monitors only let the user edit their connected alerts.
            <MonitorBuilderNode detector={detector} unsavedValues={{workflowIds}} />
          )}
        </form.Subscribe>

        <EditLayout.Body>
          <Stack gap="2xl" maxWidth={maxWidth}>
            <StaticSections project={project} />
            <AutomateSection
              form={form}
              fields={{workflowIds: 'workflowIds'}}
              project={project}
            />
          </Stack>
        </EditLayout.Body>

        <EditLayout.Footer maxWidth={maxWidth}>
          <LinkButton
            variant="secondary"
            size="sm"
            to={makeMonitorDetailsPathname(organization.slug, detector.id)}
          >
            {t('Cancel')}
          </LinkButton>
          <form.SubmitButton
            size="sm"
            disabled={!canEditWorkflowConnections}
            tooltipProps={{
              title: canEditWorkflowConnections
                ? undefined
                : getNoPermissionToEditMonitorTooltip(),
            }}
          >
            {t('Save')}
          </form.SubmitButton>
        </EditLayout.Footer>
      </form.AppForm>
    </EditLayout>
  );
}
