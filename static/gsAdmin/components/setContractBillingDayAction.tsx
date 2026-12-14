import {z} from 'zod';

import {Button} from '@sentry/scraps/button';
import {defaultFormOptions, useScrapsForm} from '@sentry/scraps/form';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Heading, Text} from '@sentry/scraps/text';

import type {AdminActionModalProps} from 'admin/components/adminConfirmationModal';
import {
  adminAuditDefaults,
  adminAuditParams,
  adminAuditSchema,
} from 'admin/components/adminConfirmationModal';

const BILLING_DAY_ERROR = 'Enter a whole number from 1 to 31';

const schema = adminAuditSchema.extend({
  billingDayOfMonth: z
    .number({error: BILLING_DAY_ERROR})
    .int(BILLING_DAY_ERROR)
    .min(1, BILLING_DAY_ERROR)
    .max(31, BILLING_DAY_ERROR),
});

const defaultValues: typeof adminAuditDefaults & {billingDayOfMonth: number | null} = {
  billingDayOfMonth: null,
  ...adminAuditDefaults,
};

/**
 * Modal for moving the current contract to a new billing day
 */
export function SetContractBillingDayAction({
  Header,
  Body,
  Footer,
  closeModal,
  onConfirm,
}: AdminActionModalProps) {
  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues,
    validators: {onDynamic: schema},
    onSubmit: ({value}) =>
      onConfirm({billingDayOfMonth: value.billingDayOfMonth, ...adminAuditParams(value)})
        .then(closeModal)
        .catch(() => {}),
  });

  return (
    <form.AppForm form={form}>
      <Header closeButton>
        <Heading as="h4">Set Billing Day</Heading>
      </Header>
      <Body>
        <Stack gap="xl">
          <Text>
            Bill this customer on a new day of the month. The current on-demand period
            ends on the next billing day, so it can get shorter or longer, and the billing
            period moves to the new day in the month it already ends in. Day 31 falls on
            the last day of shorter months. No invoice or proration is created.
          </Text>
          <form.AppField name="billingDayOfMonth">
            {field => (
              <field.Layout.Stack label="Billing day of month">
                <field.Number
                  min={1}
                  max={31}
                  placeholder="1-31"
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
