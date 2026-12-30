import {useMutation} from '@tanstack/react-query';
import moment from 'moment-timezone';
import {z} from 'zod';

import {Button} from '@sentry/scraps/button';
import {defaultFormOptions, setFieldErrors, useScrapsForm} from '@sentry/scraps/form';
import {Stack} from '@sentry/scraps/layout';
import {openModal, type ModalRenderProps} from '@sentry/scraps/modal';
import {Text} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';

import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {requestErrorToFieldErrors} from 'sentry/utils/requestError/requestErrorToFieldErrors';

import {ticketUrlSchema} from 'admin/components/adminConfirmationModal';
import {displayPriceWithCents} from 'getsentry/utils/billing';

export function formatCreditExpiry(expiresAt: string): string {
  return `${moment.utc(expiresAt).format('ll')}, 00:00 UTC`;
}

interface RemoveCreditModalProps extends ModalRenderProps {
  amountCents: number;
  expiresAt: string;
  onSuccess: () => void;
  orgId: string;
}

function RemoveCreditModal({
  orgId,
  amountCents,
  expiresAt,
  onSuccess,
  closeModal,
  Header,
  Body,
  Footer,
}: RemoveCreditModalProps) {
  const remaining = displayPriceWithCents({cents: amountCents});
  const schema = z.object({
    creditAmount: z
      .number()
      .nullable()
      .refine(
        (value): value is number =>
          value !== null && value > 0 && Math.round(value * 100) <= amountCents,
        `Enter an amount up to ${remaining}`
      ),
    ticketUrl: ticketUrlSchema,
    notes: z.string().max(500),
  });

  const mutation = useMutation({
    mutationFn: (data: {creditAmount: number; notes: string; ticketUrl: string}) =>
      fetchMutation({
        method: 'POST',
        url: getApiUrl('/_admin/customers/$organizationIdOrSlug/balance-changes/', {
          path: {organizationIdOrSlug: orgId},
        }),
        data: {...data, creditAmount: -Math.round(data.creditAmount * 100), expiresAt},
      }),
    onSuccess: () => {
      toast.success('Credit removed');
      onSuccess();
      closeModal();
    },
    onError: error => {
      if (
        error instanceof RequestError &&
        setFieldErrors(form, requestErrorToFieldErrors(error, form.state.values))
      ) {
        return;
      }
      toast.error(
        error instanceof RequestError && typeof error.responseJSON?.detail === 'string'
          ? error.responseJSON.detail
          : 'Unable to remove credit.'
      );
    },
  });

  const defaultValues: z.input<typeof schema> = {
    creditAmount: amountCents / 100,
    ticketUrl: '',
    notes: '',
  };
  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues,
    validators: {onDynamic: schema},
    onSubmit: ({value}) => mutation.mutateAsync(schema.parse(value)).catch(() => {}),
  });

  return (
    <form.AppForm form={form}>
      <Header title="Remove Expiring Credit" />
      <Body>
        <Stack gap="lg">
          <Text>
            <Text bold>{remaining}</Text> expires {formatCreditExpiry(expiresAt)}. Other
            credit on this account is not affected.
          </Text>
          <form.AppField name="creditAmount">
            {field => (
              <field.Layout.Stack label="Amount to Remove" hintText="In dollars" required>
                <field.Number
                  value={field.state.value}
                  onChange={field.handleChange}
                  disabled={mutation.isPending}
                />
              </field.Layout.Stack>
            )}
          </form.AppField>
          <form.AppField name="ticketUrl">
            {field => (
              <field.Layout.Stack label="Ticket URL">
                <field.Input
                  type="url"
                  value={field.state.value}
                  onChange={field.handleChange}
                  disabled={mutation.isPending}
                />
              </field.Layout.Stack>
            )}
          </form.AppField>
          <form.AppField name="notes">
            {field => (
              <field.Layout.Stack label="Notes">
                <field.Input
                  value={field.state.value}
                  onChange={field.handleChange}
                  maxLength={500}
                  disabled={mutation.isPending}
                />
              </field.Layout.Stack>
            )}
          </form.AppField>
        </Stack>
      </Body>
      <Footer>
        <Button onClick={closeModal}>Cancel</Button>
        <form.SubmitButton>Remove Credit</form.SubmitButton>
      </Footer>
    </form.AppForm>
  );
}

export const openRemoveCreditModal = (
  opts: Omit<RemoveCreditModalProps, keyof ModalRenderProps>
) => openModal(deps => <RemoveCreditModal {...deps} {...opts} />);
