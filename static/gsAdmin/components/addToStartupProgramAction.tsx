import {useMutation} from '@tanstack/react-query';
import moment from 'moment-timezone';
import {z} from 'zod';

import {Button} from '@sentry/scraps/button';
import {defaultFormOptions, setFieldErrors, useScrapsForm} from '@sentry/scraps/form';
import {Grid, Stack} from '@sentry/scraps/layout';
import type {ModalRenderProps} from '@sentry/scraps/modal';
import {openModal} from '@sentry/scraps/modal';
import {Text} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';

import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {requestErrorToFieldErrors} from 'sentry/utils/requestError/requestErrorToFieldErrors';

import {ticketUrlSchema} from 'admin/components/adminConfirmationModal';
import {expiresAtSchema} from 'admin/components/changeBalanceAction';
import type {Subscription} from 'getsentry/types';
import {formatBalance} from 'getsentry/utils/billing';

const STARTUP_PROGRAM_OPTIONS = [
  {value: 'ycombinator', label: 'ycombinator'},
  {value: 'sentryforstartups', label: 'sentryforstartups'},
  {value: 'a16z', label: 'a16z'},
  {value: 'accelatoms', label: 'accelatoms'},
  {value: 'accelfam', label: 'accelfam'},
  {value: 'renderstack', label: 'renderstack'},
  {value: 'finpack', label: 'finpack'},
  {value: 'betaworks', label: 'betaworks'},
  {value: 'alchemist', label: 'alchemist'},
  {value: 'antler', label: 'antler'},
  {value: 'afore capital', label: 'afore capital'},
  {value: 'mass ai coalition', label: 'mass ai coalition'},
  {value: 'other', label: 'Enter custom notes'},
];

const DEFAULT_CREDIT_TERM_MONTHS = 12;

// Programs whose credit lasts longer than the default. Keep in sync with
// CREDIT_TERM_MONTHS in getsentry/startup-program.
const CREDIT_TERM_MONTHS: Record<string, number> = {
  ycombinator: 24,
  a16z: 24,
  accelatoms: 24,
  'afore capital': 24,
};

function getDefaultExpiry(program: string) {
  return moment
    .utc()
    .add(CREDIT_TERM_MONTHS[program] ?? DEFAULT_CREDIT_TERM_MONTHS, 'months')
    .format('YYYY-MM-DD');
}

const DEFAULT_PROGRAM = 'sentryforstartups';

const schema = z.object({
  creditAmount: z
    .number()
    .nullable()
    .refine(
      (value): value is number => value !== null && value !== 0,
      'Enter a non-zero credit amount'
    ),
  expiresAt: expiresAtSchema,
  ticketUrl: ticketUrlSchema,
  notes: z.string(),
  customNotes: z.string().max(500),
});

type StartupCredit = {
  creditAmount: number;
  notes: string;
  ticketUrl: string;
  expiresAt?: string;
};

interface AddToStartupProgramModalProps extends ModalRenderProps {
  onSuccess: () => void;
  orgId: string;
  subscription: Subscription;
}

function AddToStartupProgramModal({
  orgId,
  onSuccess,
  subscription,
  closeModal,
  Header,
  Body,
  Footer,
}: AddToStartupProgramModalProps) {
  const mutation = useMutation({
    mutationFn: (data: StartupCredit) =>
      fetchMutation({
        method: 'POST',
        url: getApiUrl('/_admin/customers/$organizationIdOrSlug/balance-changes/', {
          path: {organizationIdOrSlug: orgId},
        }),
        data: {...data, creditAmount: Math.round(data.creditAmount * 100)},
      }),
    onSuccess: () => {
      toast.success('Customer added to startup program');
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
          : 'Unable to add customer to startup program.'
      );
    },
  });

  const defaultValues: z.input<typeof schema> = {
    creditAmount: 5000,
    expiresAt: getDefaultExpiry(DEFAULT_PROGRAM),
    ticketUrl: '',
    notes: DEFAULT_PROGRAM,
    customNotes: '',
  };
  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues,
    validators: {onDynamic: schema},
    onSubmit: ({value}) => {
      const parsed = schema.parse(value);
      return mutation
        .mutateAsync({
          creditAmount: parsed.creditAmount,
          ...(parsed.expiresAt ? {expiresAt: parsed.expiresAt} : {}),
          ticketUrl: parsed.ticketUrl,
          notes: parsed.notes === 'other' ? parsed.customNotes : parsed.notes,
        })
        .catch(() => {});
    },
  });

  return (
    <form.AppForm form={form}>
      <Header title="Add to Startup Program" />
      <Body>
        <Stack gap="lg">
          <Text>
            <Text bold>Current Balance: </Text>
            {formatBalance(subscription.accountBalance)}
          </Text>
          <form.AppField name="notes">
            {field => (
              <field.Layout.Stack
                label="Program"
                hintText="Saved as the note on this credit. Changing it resets the expiry date."
              >
                <field.Select
                  value={field.state.value}
                  onChange={program => {
                    field.handleChange(program);
                    form.setFieldValue('expiresAt', getDefaultExpiry(program));
                  }}
                  options={STARTUP_PROGRAM_OPTIONS}
                  disabled={mutation.isPending}
                />
              </field.Layout.Stack>
            )}
          </form.AppField>
          <form.Subscribe selector={state => state.values.notes}>
            {notes =>
              notes === 'other' ? (
                <form.AppField name="customNotes">
                  {field => (
                    <field.Layout.Stack label="Custom Notes">
                      <field.Input
                        value={field.state.value}
                        onChange={field.handleChange}
                        maxLength={500}
                        disabled={mutation.isPending}
                      />
                    </field.Layout.Stack>
                  )}
                </form.AppField>
              ) : null
            }
          </form.Subscribe>
          <Grid
            columns={{zero: 'minmax(0, 1fr)', lg: 'repeat(2, minmax(0, 1fr))'}}
            gap="lg"
          >
            <form.AppField name="creditAmount">
              {field => (
                <field.Layout.Stack
                  label="Credit Amount"
                  hintText="In dollars. Enter a negative amount to remove credit."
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
            <form.Subscribe selector={state => (state.values.creditAmount ?? 0) < 0}>
              {isRemoving => (
                <form.AppField name="expiresAt">
                  {field => (
                    <field.Layout.Stack
                      label="Expires On"
                      hintText={
                        isRemoving
                          ? 'Only credit with this date is removed. Leave blank to remove the earliest to expire.'
                          : 'Credit stops working at 00:00 UTC on this date. Leave blank for no expiry.'
                      }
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
              )}
            </form.Subscribe>
          </Grid>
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
        </Stack>
      </Body>
      <Footer>
        <Button onClick={closeModal}>Cancel</Button>
        <form.SubmitButton>Submit</form.SubmitButton>
      </Footer>
    </form.AppForm>
  );
}

export const triggerAddToStartupProgramModal = (
  opts: Omit<AddToStartupProgramModalProps, keyof ModalRenderProps>
) => openModal(deps => <AddToStartupProgramModal {...deps} {...opts} />);
