import {useMutation} from '@tanstack/react-query';
import {z} from 'zod';

import {Button} from '@sentry/scraps/button';
import {ScrapsForm, defaultFormValidators, useScrapsForm} from '@sentry/scraps/form';
import {Flex, Stack} from '@sentry/scraps/layout';
import type {ModalRenderProps} from '@sentry/scraps/modal';
import {Heading} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';

import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {RequestError} from 'sentry/utils/requestError/requestError';

const email = z.email('Enter a valid email address');
const optionalEmail = z.union([z.literal(''), email]);

// The delivery address is only optional in dry run mode.
const schema = z.discriminatedUnion('dryRun', [
  z.object({dryRun: z.literal(false), targetEmail: optionalEmail, deliveryEmail: email}),
  z.object({
    dryRun: z.literal(true),
    targetEmail: optionalEmail,
    deliveryEmail: optionalEmail,
  }),
]);

type WeeklyEmailData = {deliveryEmail: string; dryRun: boolean; targetEmail: string};

const defaultValues: WeeklyEmailData = {
  targetEmail: '',
  deliveryEmail: '',
  dryRun: false,
};

/**
 * Modal for sending an organization's weekly report
 */
export function SendWeeklyEmailAction({
  Header,
  Body,
  Footer,
  closeModal,
  orgId,
}: ModalRenderProps & {orgId: string}) {
  const mutation = useMutation({
    mutationFn: (data: WeeklyEmailData) =>
      fetchMutation({
        method: 'POST',
        url: getApiUrl('/customers/$organizationIdOrSlug/send-weekly-email/', {
          path: {organizationIdOrSlug: orgId},
        }),
        data,
      }),
    onSuccess: () => {
      toast.success('Email queued');
      closeModal();
    },
    onError: error => {
      if (error instanceof RequestError && error.status === 404) {
        toast.error('User is not a member of the organization!');
        return;
      }
      toast.error(
        (error instanceof RequestError && error.responseText) ||
          'Unable to send the weekly report.'
      );
    },
  });

  const form = useScrapsForm({
    defaultValues,
    validators: defaultFormValidators(schema),
    onSubmit: ({value}) => mutation.mutateAsync(value).catch(() => {}),
  });

  return (
    <ScrapsForm form={form}>
      <Header closeButton>
        <Heading as="h4">Send Weekly Report</Heading>
      </Header>
      <Body>
        <Stack gap="xl">
          <form.Field name="targetEmail">
            {field => (
              <field.Layout.Stack
                label="Target User Email"
                hintText="The weekly email will be generated based on this user. If left empty the email will be generated for a user with access to all projects"
              >
                <field.Input
                  autoFocus
                  type="email"
                  value={field.value}
                  onChange={field.handleChange}
                />
              </field.Layout.Stack>
            )}
          </form.Field>
          <form.Subscribe selector={state => state.values.dryRun}>
            {dryRun => (
              <form.Field name="deliveryEmail">
                {field => (
                  <field.Layout.Stack
                    label="Delivery email address"
                    hintText="The weekly email will be sent to this address."
                    required={!dryRun}
                  >
                    <field.Input
                      type="email"
                      value={field.value}
                      onChange={field.handleChange}
                    />
                  </field.Layout.Stack>
                )}
              </form.Field>
            )}
          </form.Subscribe>
          <form.Field name="dryRun">
            {field => (
              <field.Layout.Stack
                label="Dry Run"
                hintText="When enabled, generates the report without sending an email for performance testing. Delivery email address is not required in dry run mode. When disabled, a delivery email address must be provided."
              >
                <field.Switch checked={field.value} onChange={field.handleChange} />
              </field.Layout.Stack>
            )}
          </form.Field>
        </Stack>
      </Body>
      <Footer>
        <Flex align="center" gap="xl">
          <Button onClick={closeModal}>Cancel</Button>
          <form.SubmitButton variant="danger">Send</form.SubmitButton>
        </Flex>
      </Footer>
    </ScrapsForm>
  );
}
