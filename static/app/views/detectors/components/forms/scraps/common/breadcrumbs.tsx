import {withFieldGroup} from '@sentry/scraps/form';

import {t} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useDetectorFormContext} from 'sentry/views/detectors/components/forms/context';
import {
  makeMonitorBasePathname,
  makeMonitorTypePathname,
} from 'sentry/views/detectors/pathnames';
import {getDetectorTypeLabel} from 'sentry/views/detectors/utils/detectorTypeConfig';
import {TopBar} from 'sentry/views/navigation/topBar';

export const DetectorFormBreadcrumbs = withFieldGroup({
  defaultValues: {name: ''},
  render: function DetectorFormBreadcrumbs({group}) {
    const organization = useOrganization();
    const {detectorType, setHasSetDetectorName} = useDetectorFormContext();

    return (
      <group.Field name="name">
        {field => (
          <TopBar.Slot
            name="breadcrumbs"
            title={{
              type: 'editable-title',
              allowEmpty: true,
              // Name errors come from the server via setFieldErrors, which the field's type can't see.
              error: (field.state.meta.errors[0] as {message: string} | undefined)
                ?.message,
              value: field.state.value,
              onChange: newValue => {
                setHasSetDetectorName(true);
                field.handleChange(newValue);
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
        )}
      </group.Field>
    );
  },
});
