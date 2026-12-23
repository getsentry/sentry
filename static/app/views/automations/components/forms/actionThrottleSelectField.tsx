import {t} from 'sentry/locale';

import {useAutomationFormContext} from './context';

const FREQUENCY_OPTIONS = [
  {value: 0, label: t('Get notified on every trigger')},
  {value: 5, label: t('5 minutes')},
  {value: 10, label: t('10 minutes')},
  {value: 30, label: t('30 minutes')},
  {value: 60, label: t('60 minutes')},
  {value: 180, label: t('3 hours')},
  {value: 720, label: t('12 hours')},
  {value: 1440, label: t('24 hours')},
  {value: 10080, label: t('1 week')},
  {value: 43200, label: t('30 days')},
];

export function ActionThrottleSelectField() {
  const {form} = useAutomationFormContext();
  return (
    <form.AppField name="frequency">
      {field => (
        <field.Layout.Stack label={t('Action Throttle')} required>
          <field.Select
            value={field.state.value}
            onChange={field.handleChange}
            options={FREQUENCY_OPTIONS}
          />
        </field.Layout.Stack>
      )}
    </form.AppField>
  );
}
