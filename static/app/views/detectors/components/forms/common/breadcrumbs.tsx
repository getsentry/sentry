import {useContext} from 'react';
import {IconEdit} from '@sentry/icons/edit';
import {IconWarning} from '@sentry/icons/warning';
import {observer} from 'mobx-react-lite';

import {Button} from '@sentry/scraps/button';

import {FormContext} from 'sentry/components/forms/formContext';
import {useFormField} from 'sentry/components/workflowEngine/form/useFormField';
import {t} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useDetectorFormContext} from 'sentry/views/detectors/components/forms/context';
import {
  makeMonitorBasePathname,
  makeMonitorTypePathname,
} from 'sentry/views/detectors/pathnames';
import {getDetectorTypeLabel} from 'sentry/views/detectors/utils/detectorTypeConfig';
import {TopBar} from 'sentry/views/navigation/topBar';

import {useOpenRenameDetectorModal} from './renameDetectorModal';

/**
 * Breadcrumbs with the monitor's name, renamed from a modal. Shared by both
 * form systems.
 */
export function DetectorNameBreadcrumbs({
  value,
  error,
  onChange,
}: {
  onChange: (name: string) => void;
  value: string;
  error?: string;
}) {
  const organization = useOrganization();
  const {detectorType, setHasSetDetectorName} = useDetectorFormContext();
  const openRenameModal = useOpenRenameDetectorModal(name => {
    setHasSetDetectorName(true);
    onChange(name);
  });

  return (
    <TopBar.Slot
      name="breadcrumbs"
      title={{
        type: 'page-title',
        label: value || t('New Monitor'),
        trailingActions: {
          type: 'button',
          element: (
            <Button
              size="zero"
              variant="transparent"
              aria-label={t('Rename monitor')}
              // Name errors come back from the server on submit. The title is
              // read-only, so the rename button is where they surface.
              tooltipProps={{title: error ?? t('Rename monitor')}}
              icon={error ? <IconWarning variant="danger" /> : <IconEdit />}
              onClick={() => openRenameModal(value)}
            />
          ),
        },
      }}
      items={[
        {
          type: 'link',
          label: t('Monitors'),
          to: makeMonitorBasePathname(organization.slug),
        },
        {
          type: 'link',
          label: getDetectorTypeLabel(detectorType),
          to: makeMonitorTypePathname(organization.slug, detectorType),
        },
      ]}
    />
  );
}

/**
 * Remove once all detector forms have migrated to the new form system.
 */
export const DetectorFormBreadcrumbs = observer(function DetectorFormBreadcrumbs() {
  const {form} = useContext(FormContext);
  const value = useFormField<string>('name');
  return (
    <DetectorNameBreadcrumbs
      value={value || ''}
      error={form?.getError('name')}
      onChange={newValue => form?.setValue('name', newValue)}
    />
  );
});
