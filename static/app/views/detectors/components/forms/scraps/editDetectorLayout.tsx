import {useTheme} from '@emotion/react';

import {LinkButton} from '@sentry/scraps/button';
import {Container} from '@sentry/scraps/layout';
import {Separator} from '@sentry/scraps/separator';

import {EditLayout} from 'sentry/components/workflowEngine/layout/edit';
import {t} from 'sentry/locale';
import type {Detector} from 'sentry/types/workflowEngine/detectors';
import {useOrganization} from 'sentry/utils/useOrganization';
import {
  DeleteDetectorAction,
  DisableDetectorAction,
} from 'sentry/views/detectors/components/details/common/actions';
import type {
  DetectorBaseValues,
  DetectorForm,
} from 'sentry/views/detectors/components/forms/detectorForm';
import {MonitorFeedbackButton} from 'sentry/views/detectors/components/monitorFeedbackButton';
import {makeMonitorDetailsPathname} from 'sentry/views/detectors/pathnames';
import {useCanEditDetector} from 'sentry/views/detectors/utils/useCanEditDetector';

import {MonitorBuilderNode} from './common/monitorBuilderLLMContext';
import {DetectorFormProjectProvider} from './common/useDetectorFormProject';

export function EditDetectorLayout<T extends DetectorBaseValues>({
  breadcrumbs,
  children,
  detector,
  form,
  extraFooterButton,
  previewChart,
}: {
  breadcrumbs: React.ReactNode;
  children: React.ReactNode;
  detector: Detector;
  form: DetectorForm<T>;
  extraFooterButton?: React.ReactNode;
  previewChart?: React.ReactNode;
}) {
  const theme = useTheme();
  const organization = useOrganization();
  const maxWidth = theme.breakpoints.xl;
  const canEditDetector = useCanEditDetector({
    detectorType: detector.type,
    projectId: detector.projectId,
  });

  return (
    <EditLayout formId={form.formId}>
      <form.AppForm form={form}>
        <DetectorFormProjectProvider form={form}>
          <EditLayout.Header maxWidth={maxWidth}>
            {breadcrumbs}
            <Container>
              <EditLayout.Actions>
                <MonitorFeedbackButton />
              </EditLayout.Actions>
            </Container>
            {previewChart && (
              <EditLayout.HeaderFields>{previewChart}</EditLayout.HeaderFields>
            )}
          </EditLayout.Header>

          <form.Subscribe selector={state => state.values}>
            {values => <MonitorBuilderNode detector={detector} values={values} />}
          </form.Subscribe>

          <EditLayout.Body maxWidth={maxWidth}>{children}</EditLayout.Body>

          <EditLayout.Footer maxWidth={maxWidth}>
            <DisableDetectorAction detector={detector} />
            <DeleteDetectorAction detector={detector} />
            {extraFooterButton}
            {(canEditDetector || extraFooterButton) && (
              <Separator orientation="vertical" />
            )}
            <LinkButton
              variant="secondary"
              size="sm"
              to={makeMonitorDetailsPathname(organization.slug, detector.id)}
            >
              {t('Cancel')}
            </LinkButton>
            <form.SubmitButton size="sm">{t('Save')}</form.SubmitButton>
          </EditLayout.Footer>
        </DetectorFormProjectProvider>
      </form.AppForm>
    </EditLayout>
  );
}
