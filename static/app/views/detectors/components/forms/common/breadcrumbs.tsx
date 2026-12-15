import {useContext} from 'react';
import {observer} from 'mobx-react-lite';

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

/**
 * Breadcrumbs with the monitor's editable name, shared by both form systems.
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

  return (
    <TopBar.Slot
      name="breadcrumbs"
      title={{
        type: 'editable-title',
        allowEmpty: true,
        error,
        value,
        onChange: newValue => {
          setHasSetDetectorName(true);
          onChange(newValue);
        },
        placeholder: t('New Monitor'),
        'aria-label': t('Monitor Name'),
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
