import {IconEdit} from '@sentry/icons/edit';
import {IconWarning} from '@sentry/icons/warning';

import {Button} from '@sentry/scraps/button';
import {withFieldGroup} from '@sentry/scraps/form';

import {t} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useOpenRenameDetectorModal} from 'sentry/views/detectors/components/forms/common/renameDetectorModal';
import {useDetectorFormContext} from 'sentry/views/detectors/components/forms/context';
import {
  makeMonitorBasePathname,
  makeMonitorTypePathname,
} from 'sentry/views/detectors/pathnames';
import {getDetectorTypeLabel} from 'sentry/views/detectors/utils/detectorTypeConfig';
import {TopBar} from 'sentry/views/navigation/topBar';

export const DetectorFormBreadcrumbs = withFieldGroup({
  defaultValues: {name: ''},
  render: ({group}) => (
    <group.Field name="name">
      {field => (
        <DetectorNameBreadcrumbs
          value={field.state.value}
          // Name errors come from the server via setFieldErrors, which the field's type can't see.
          error={(field.state.meta.errors[0] as {message: string} | undefined)?.message}
          onChange={field.handleChange}
        />
      )}
    </group.Field>
  ),
});

/**
 * Breadcrumbs with the monitor's name, renamed from a modal.
 */
function DetectorNameBreadcrumbs({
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
