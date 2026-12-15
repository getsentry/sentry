import {z} from 'zod';

import {Button} from '@sentry/scraps/button';
import {defaultFormOptions, useScrapsForm} from '@sentry/scraps/form';
import type {ModalRenderProps} from '@sentry/scraps/modal';
import {Heading} from '@sentry/scraps/text';

import {t} from 'sentry/locale';
import {
  classifierMonitorSchema,
  getDefaultMonitorSettings,
  useCreateClassifierMonitor,
} from 'sentry/views/classifiers/hooks/useClassifierMonitors';
import type {TelemetryClassifier} from 'sentry/views/classifiers/types';

import {ClassifierMonitorFields} from './classifierMonitorFields';

export function CreateClassifierMonitorModal({
  Header,
  Body,
  Footer,
  closeModal,
  classifier,
}: ModalRenderProps & {classifier: TelemetryClassifier}) {
  const {createMonitor, missingChannelMessage, notificationProps} =
    useCreateClassifierMonitor();
  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues: {monitor: getDefaultMonitorSettings(classifier.dataset)},
    validators: {onDynamic: z.object({monitor: classifierMonitorSchema})},
    onSubmit: ({value}) =>
      createMonitor(classifier, value.monitor)
        .then(closeModal)
        .catch(() => {}),
  });

  return (
    <form.AppForm form={form}>
      <Header closeButton>
        <Heading as="h4">{t('Set up alerts')}</Heading>
      </Header>
      <Body>
        <ClassifierMonitorFields
          form={form}
          fields="monitor"
          dataset={classifier.dataset}
          notificationProps={notificationProps}
        />
      </Body>
      <Footer>
        <Button onClick={closeModal}>{t('Cancel')}</Button>
        <form.SubmitButton
          disabled={!!missingChannelMessage}
          tooltipProps={{title: missingChannelMessage}}
        >
          {t('Create monitor')}
        </form.SubmitButton>
      </Footer>
    </form.AppForm>
  );
}
