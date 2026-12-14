import {useTheme} from '@emotion/react';

import {LinkButton} from '@sentry/scraps/button';
import {Container} from '@sentry/scraps/layout';

import {EditLayout} from 'sentry/components/workflowEngine/layout/edit';
import {t} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useDetectorFormContext} from 'sentry/views/detectors/components/forms/context';
import type {
  DetectorBaseValues,
  DetectorForm,
} from 'sentry/views/detectors/components/forms/detectorForm';
import {MonitorFeedbackButton} from 'sentry/views/detectors/components/monitorFeedbackButton';
import {
  makeMonitorCreatePathname,
  makeMonitorDetailsPathname,
} from 'sentry/views/detectors/pathnames';

import {DetectorFormProjectProvider} from './common/useDetectorFormProject';

export function NewDetectorLayout<T extends DetectorBaseValues>({
  breadcrumbs,
  children,
  form,
  disabledCreate,
  extraFooterButton,
  previewChart,
}: {
  breadcrumbs: React.ReactNode;
  children: React.ReactNode;
  form: DetectorForm<T>;
  disabledCreate?: string;
  extraFooterButton?: React.ReactNode;
  previewChart?: React.ReactNode;
}) {
  const theme = useTheme();
  const organization = useOrganization();
  const {duplicateDetector} = useDetectorFormContext();
  const maxWidth = theme.breakpoints.xl;
  const backPath = duplicateDetector
    ? makeMonitorDetailsPathname(organization.slug, duplicateDetector.id)
    : makeMonitorCreatePathname(organization.slug);

  return (
    <EditLayout formId={form.formId}>
      <form.AppForm form={form}>
        <DetectorFormProjectProvider form={form}>
          <EditLayout.Header maxWidth={maxWidth}>
            {breadcrumbs}
            <Container>
              <MonitorFeedbackButton />
            </Container>
            {previewChart && (
              <EditLayout.HeaderFields>{previewChart}</EditLayout.HeaderFields>
            )}
          </EditLayout.Header>

          <EditLayout.Body maxWidth={maxWidth}>{children}</EditLayout.Body>

          <EditLayout.Footer label={t('Step 2 of 2')} maxWidth={maxWidth}>
            <LinkButton variant="secondary" to={backPath}>
              {duplicateDetector ? t('Cancel') : t('Back')}
            </LinkButton>
            {extraFooterButton}
            <form.SubmitButton
              disabled={Boolean(disabledCreate)}
              tooltipProps={{title: disabledCreate}}
            >
              {t('Create Monitor')}
            </form.SubmitButton>
          </EditLayout.Footer>
        </DetectorFormProjectProvider>
      </form.AppForm>
    </EditLayout>
  );
}
