import moment from 'moment-timezone';
import {z} from 'zod';

import {Alert} from '@sentry/scraps/alert';
import {Button} from '@sentry/scraps/button';
import {defaultFormOptions, useScrapsForm} from '@sentry/scraps/form';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Heading} from '@sentry/scraps/text';

import type {AdminActionModalProps} from 'admin/components/adminConfirmationModal';
import {
  adminAuditDefaults,
  adminAuditParams,
  adminAuditSchema,
} from 'admin/components/adminConfirmationModal';
import type {Subscription} from 'getsentry/types';
import {isTrial} from 'getsentry/utils/billing';

type Props = AdminActionModalProps & {
  subscription: Subscription;
  startEnterpriseTrial?: boolean;
};

const schema = adminAuditSchema.extend({
  trialDays: z
    .number({error: 'Enter a number of days greater than zero'})
    .int()
    .positive('Enter a number of days greater than zero'),
});

/**
 * Modal for starting or extending a subscription trial
 */
export function TrialSubscriptionAction({
  Header,
  Body,
  Footer,
  closeModal,
  onConfirm,
  subscription,
  startEnterpriseTrial,
}: Props) {
  const defaultValues: typeof adminAuditDefaults & {trialDays: number | null} = {
    trialDays: subscription.isEnterpriseTrial || startEnterpriseTrial ? 28 : 14,
    ...adminAuditDefaults,
  };

  const title = startEnterpriseTrial
    ? 'Start Enterprise Trial'
    : isTrial(subscription)
      ? 'Extend Trial'
      : 'Start Trial';

  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues,
    validators: {onDynamic: schema},
    // The trial plan is resolved server-side: new enterprise trials always
    // start on the latest tier.
    onSubmit: ({value}) =>
      onConfirm({
        trialDays: value.trialDays,
        ...(startEnterpriseTrial && {startEnterpriseTrial}),
        ...adminAuditParams(value),
      })
        .then(closeModal)
        .catch(() => {}),
  });

  return (
    <form.AppForm form={form}>
      <Header closeButton>
        <Heading as="h4">{title}</Heading>
      </Header>
      <Body>
        <Stack gap="xl">
          {startEnterpriseTrial && (
            <Alert variant="info">
              Spike protection will need to be manually disabled.
            </Alert>
          )}
          <form.AppField name="trialDays">
            {field => {
              const trialEndDate = moment(
                (!startEnterpriseTrial && subscription.trialEnd) || undefined
              )
                .add(field.state.value ?? 0, 'days')
                .format('MMMM Do YYYY');

              return (
                <field.Layout.Stack
                  label="Number of Days"
                  hintText={`Their trial will end on ${trialEndDate}`}
                >
                  <field.Number value={field.state.value} onChange={field.handleChange} />
                </field.Layout.Stack>
              );
            }}
          </form.AppField>
          <Stack gap="lg">
            <form.AppField name="ticketURL">
              {field => (
                <field.Layout.Stack label="TicketURL">
                  <field.Input
                    type="url"
                    value={field.state.value}
                    onChange={field.handleChange}
                  />
                </field.Layout.Stack>
              )}
            </form.AppField>
            <form.AppField name="notes">
              {field => (
                <field.Layout.Stack label="Notes">
                  <field.TextArea
                    autosize
                    value={field.state.value}
                    onChange={field.handleChange}
                  />
                </field.Layout.Stack>
              )}
            </form.AppField>
          </Stack>
        </Stack>
      </Body>
      <Footer>
        <Flex align="center" gap="xl">
          <Button onClick={closeModal}>Cancel</Button>
          <form.SubmitButton>Confirm</form.SubmitButton>
        </Flex>
      </Footer>
    </form.AppForm>
  );
}
