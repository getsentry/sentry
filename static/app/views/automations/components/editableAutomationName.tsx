import {t} from 'sentry/locale';
import {makeAutomationBasePathname} from 'sentry/utils/url/automationPathnames';
import {useOrganization} from 'sentry/utils/useOrganization';
import {TopBar} from 'sentry/views/navigation/topBar';

import {useAutomationFormContext, useAutomationFormValue} from './forms/context';

export function EditableAutomationName() {
  const organization = useOrganization();
  const {form, setHasSetAutomationName} = useAutomationFormContext();
  const value = useAutomationFormValue('name');

  return (
    <TopBar.Slot
      name="breadcrumbs"
      title={{
        type: 'editable-title',
        allowEmpty: true,
        value,
        onChange: newValue => {
          // Mark that the user has manually set the automation name
          setHasSetAutomationName(true);
          form.setFieldValue('name', newValue);
        },
        placeholder: t('New Alert'),
        'aria-label': t('Alert Name'),
      }}
      items={[
        {
          type: 'link',
          label: t('Alerts'),
          to: makeAutomationBasePathname(organization.slug),
        },
      ]}
    />
  );
}
