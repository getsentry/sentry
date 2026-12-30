import {useMutation, useQuery} from '@tanstack/react-query';
import moment from 'moment-timezone';
import {z} from 'zod';

import {Alert} from '@sentry/scraps/alert';
import {Button} from '@sentry/scraps/button';
import {defaultFormOptions, setFieldErrors, useScrapsForm} from '@sentry/scraps/form';
import {Stack} from '@sentry/scraps/layout';
import type {ModalRenderProps} from '@sentry/scraps/modal';
import {openModal} from '@sentry/scraps/modal';
import {Table, type TableColumnConfig} from '@sentry/scraps/table';
import {Text} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';

import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {requestErrorToFieldErrors} from 'sentry/utils/requestError/requestErrorToFieldErrors';

import {ticketUrlSchema} from 'admin/components/adminConfirmationModal';
import type {Subscription} from 'getsentry/types';
import {displayPriceWithCents, formatBalance} from 'getsentry/utils/billing';

const schema = z
  .object({
    creditAmount: z
      .number()
      .nullable()
      .refine(
        (value): value is number => value !== null && value !== 0,
        'Enter a non-zero credit amount'
      ),
    expiresAt: z.string(),
    ticketUrl: ticketUrlSchema,
    notes: z.string().max(500),
  })
  .superRefine((value, ctx) => {
    if (!value.expiresAt) {
      return;
    }
    if (value.expiresAt <= moment.utc().format('YYYY-MM-DD')) {
      ctx.addIssue({
        code: 'custom',
        path: ['expiresAt'],
        message: 'Choose a date after today (UTC)',
      });
    }
  });

type Credit = {amountCents: number; expiresAt: string | null};

const CREDIT_COLUMNS: TableColumnConfig[] = [
  {key: 'remaining', width: 'minmax(min-content, auto)'},
  {key: 'expires', width: 'minmax(min-content, auto)'},
  {key: 'actions', width: 'max-content'},
];

interface CreditsTableProps {
  onRemove: (amountCents: number, expiresAt: string) => void;
  orgId: string;
}

function CreditsTable({orgId, onRemove}: CreditsTableProps) {
  const {data, isPending, isError} = useQuery(
    apiOptions.as<{balances: Credit[]}>()(
      '/_admin/customers/$organizationIdOrSlug/balance-changes/',
      {path: {organizationIdOrSlug: orgId}, staleTime: 0}
    )
  );

  // Organizations on legacy billing have a balance, but no credits to list.
  if (data?.balances.length === 0) {
    return null;
  }

  return (
    <Table
      aria-label="Credits"
      columns={CREDIT_COLUMNS}
      header={
        <Table.HeaderRow>
          <Table.HeaderCell>Remaining</Table.HeaderCell>
          <Table.HeaderCell>Expires</Table.HeaderCell>
          <Table.HeaderCell aria-label="Actions" />
        </Table.HeaderRow>
      }
    >
      {isPending ? (
        <Table.Empty>
          <LoadingIndicator />
        </Table.Empty>
      ) : isError ? (
        <Table.Error message="Failed to load the credits." />
      ) : (
        data.balances.map(({amountCents, expiresAt}) => (
          <Table.Row key={expiresAt ?? 'permanent'}>
            <Table.RowCell>{displayPriceWithCents({cents: amountCents})}</Table.RowCell>
            <Table.RowCell>
              {expiresAt ? moment.utc(expiresAt).format('ll') : 'Never'}
            </Table.RowCell>
            <Table.RowCell justify="end">
              {expiresAt ? (
                <Button size="xs" onClick={() => onRemove(amountCents, expiresAt)}>
                  Remove
                </Button>
              ) : null}
            </Table.RowCell>
          </Table.Row>
        ))
      )}
    </Table>
  );
}

type BalanceChange = {
  creditAmount: number;
  notes: string;
  ticketUrl: string;
  expiresAt?: string;
};

interface ChangeBalanceModalProps extends ModalRenderProps {
  onSuccess: () => void;
  orgId: string;
  subscription: Subscription;
}

function ChangeBalanceModal({
  orgId,
  onSuccess,
  subscription,
  closeModal,
  Header,
  Body,
  Footer,
}: ChangeBalanceModalProps) {
  const mutation = useMutation({
    mutationFn: (data: BalanceChange) =>
      fetchMutation({
        method: 'POST',
        url: getApiUrl('/_admin/customers/$organizationIdOrSlug/balance-changes/', {
          path: {organizationIdOrSlug: orgId},
        }),
        data: {...data, creditAmount: Math.round(data.creditAmount * 100)},
      }),
    onSuccess: () => {
      toast.success('Customer balance updated');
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
          : 'Unable to update customer balance.'
      );
    },
  });

  const defaultValues: z.input<typeof schema> = {
    creditAmount: null,
    expiresAt: '',
    ticketUrl: '',
    notes: '',
  };
  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues,
    validators: {onDynamic: schema},
    onSubmit: ({value}) => {
      const {expiresAt, ...change} = schema.parse(value);
      return mutation
        .mutateAsync(expiresAt ? {...change, expiresAt} : change)
        .catch(() => {});
    },
  });

  return (
    <form.AppForm form={form}>
      <Header title="Add or Remove Credit" />
      <Body>
        <Stack gap="lg">
          <Text>
            <Text bold>Current Balance: </Text>
            {formatBalance(subscription.accountBalance)}
          </Text>
          <CreditsTable
            orgId={orgId}
            onRemove={(amountCents, expiresAt) => {
              form.setFieldValue('creditAmount', -amountCents / 100);
              form.setFieldValue('expiresAt', expiresAt);
            }}
          />
          <form.AppField name="creditAmount">
            {field => (
              <field.Layout.Stack
                label="Credit Amount"
                hintText="Add or remove credit, in dollars"
                required
              >
                <field.Number
                  value={field.state.value}
                  onChange={field.handleChange}
                  disabled={mutation.isPending}
                />
              </field.Layout.Stack>
            )}
          </form.AppField>
          <form.AppField name="expiresAt">
            {field => (
              <field.Layout.Stack
                label="Expires On"
                hintText="Added credit stops working at 00:00 UTC on this date. Leave blank for credit that never expires. When removing credit, only credit with this date is removed, or the earliest to expire if blank."
              >
                <field.Input
                  type="date"
                  value={field.state.value}
                  onChange={field.handleChange}
                  disabled={mutation.isPending}
                />
              </field.Layout.Stack>
            )}
          </form.AppField>
          <form.Subscribe selector={state => state.values}>
            {({creditAmount, expiresAt}) =>
              (creditAmount ?? 0) >= 0 &&
              expiresAt &&
              expiresAt <= subscription.onDemandPeriodEnd ? (
                <Alert variant="warning">
                  This credit expires before the current period is invoiced. The period
                  ends on {moment.utc(subscription.onDemandPeriodEnd).format('ll')}, so
                  the credit won't apply to that invoice.
                </Alert>
              ) : null
            }
          </form.Subscribe>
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
        <form.SubmitButton>Submit</form.SubmitButton>
      </Footer>
    </form.AppForm>
  );
}

export const triggerChangeBalanceModal = (
  opts: Omit<ChangeBalanceModalProps, keyof ModalRenderProps>
) => openModal(deps => <ChangeBalanceModal {...deps} {...opts} />);
