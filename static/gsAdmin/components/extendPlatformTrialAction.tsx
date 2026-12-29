import {useState} from 'react';
import {useQuery} from '@tanstack/react-query';
import moment from 'moment-timezone';
import {z} from 'zod';

import {Button} from '@sentry/scraps/button';
import {defaultFormOptions, useScrapsForm} from '@sentry/scraps/form';
import {Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {apiOptions} from 'sentry/utils/api/apiOptions';
import {useApi} from 'sentry/utils/useApi';

import type {AdminActionModalProps} from 'admin/components/adminConfirmationModal';

type PlatformTrial = {
  endDate: string;
  lineItemUids: string[];
  packageUid: string | null;
  startDate: string;
};

const schema = z.object({endDate: z.string().min(1, 'Select an end date')});

export function ExtendPlatformTrialAction({
  Header,
  Body,
  Footer,
  closeModal,
  organizationId,
  onSuccess,
}: Omit<AdminActionModalProps, 'onConfirm'> & {
  onSuccess: () => void;
  organizationId: string;
}) {
  const api = useApi();
  const {data: trials = [], isPending} = useQuery(
    apiOptions.as<PlatformTrial[]>()(
      '/customers/$organizationIdOrSlug/platform-trials/',
      {path: {organizationIdOrSlug: organizationId}, staleTime: 0}
    )
  );
  const [selectedTrial, setSelectedTrial] = useState<PlatformTrial | null>(null);
  const maximumEndDate = moment.utc().add(30, 'days').format('YYYY-MM-DD');
  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues: {endDate: ''},
    validators: {onDynamic: schema},
    onSubmit: ({value}) => {
      if (!selectedTrial) {
        return;
      }
      api.request(`/customers/${organizationId}/platform-trials/extend/`, {
        method: 'POST',
        data: {
          endDate: value.endDate,
          ...(selectedTrial.packageUid
            ? {packageUid: selectedTrial.packageUid}
            : {lineItemUid: selectedTrial.lineItemUids[0]}),
        },
      });
      onSuccess();
      closeModal();
    },
  });

  return (
    <form.AppForm form={form}>
      <Header title="Extend Platform Trial" />
      <Body>
        <Stack gap="lg">
          <Text>Select an active trial and its new final day.</Text>
          {isPending ? (
            <Text>Loading active trials…</Text>
          ) : trials.length === 0 ? (
            <Text>No active platform trials.</Text>
          ) : (
            <Stack gap="sm">
              {trials.map(trial => {
                const label = trial.packageUid
                  ? `Subscription trial (${trial.packageUid})`
                  : `Product trial (${trial.lineItemUids.join(', ')})`;
                return (
                  <Button
                    key={`${trial.packageUid ?? trial.lineItemUids[0]}-${trial.startDate}`}
                    priority={selectedTrial === trial ? 'primary' : undefined}
                    onClick={() => setSelectedTrial(trial)}
                  >
                    {label} — ends {moment.utc(trial.endDate).format('MMM D, YYYY')}
                  </Button>
                );
              })}
            </Stack>
          )}
          <form.AppField name="endDate">
            {field => (
              <field.Layout.Stack
                label="New end date"
                hintText="Up to 30 days from today"
              >
                <field.Input
                  type="date"
                  max={maximumEndDate}
                  value={field.state.value}
                  onChange={field.handleChange}
                  disabled={!selectedTrial}
                />
              </field.Layout.Stack>
            )}
          </form.AppField>
        </Stack>
      </Body>
      <Footer>
        <Button onClick={closeModal}>Cancel</Button>
        <form.SubmitButton disabled={!selectedTrial}>Extend Trial</form.SubmitButton>
      </Footer>
    </form.AppForm>
  );
}
