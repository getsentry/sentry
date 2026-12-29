import {Fragment} from 'react';
import {useNavigate} from 'react-router';
import {useMutation} from '@tanstack/react-query';
import {z} from 'zod';

import {Button} from '@sentry/scraps/button';
import {defaultFormOptions, setFieldErrors, useScrapsForm} from '@sentry/scraps/form';
import {Stack} from '@sentry/scraps/layout';
import type {ModalRenderProps} from '@sentry/scraps/modal';
import {toast} from '@sentry/scraps/toast';

import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {requestErrorToFieldErrors} from 'sentry/utils/requestError/requestErrorToFieldErrors';

import type {PromoCode} from 'admin/types';

type Props = ModalRenderProps & {
  onSubmit?: (promoCode: PromoCode) => void;
  promoCode?: PromoCode;
};

const promoCodeSchema = z.object({
  isBatch: z.boolean(),
  code: z.string(),
  codePrefix: z.string(),
  count: z.number().nullable(),
  campaign: z.string(),
  isTrialPromo: z.boolean(),
  duration: z.string(),
  amount: z.number().nullable(),
  creditExpiry: z.enum(['never', 'date', 'months']),
  creditExpiresAt: z.string(),
  creditExpiresAfterMonths: z.number().nullable(),
  trialDays: z.number().nullable(),
  maxClaims: z
    .number()
    .int('Max claims must be a whole number')
    .positive('Max claims must be greater than zero')
    .nullable()
    .refine(value => value !== null, 'Max claims is required'),
  newOnly: z.boolean(),
  setExpiration: z.boolean(),
  dateExpires: z.string(),
});

const apiDurationValues = [
  'once',
  'twice',
  'three_times',
  'four_times',
  'five_times',
  'six_times',
  'seven_times',
  'eight_times',
  'nine_times',
  'ten_times',
  'eleven_times',
  'twelve_times',
];

const MAX_BATCH_COUNT = 5000;
const MAX_CREDIT_EXPIRY_MONTHS = 60;
const ONE_TIME_DURATION = '1';

const creditExpiryOptions: Array<{
  label: string;
  value: z.infer<typeof promoCodeSchema>['creditExpiry'];
}> = [
  {value: 'never', label: 'Never'},
  {value: 'date', label: 'On a date'},
  {value: 'months', label: 'A number of months after it is redeemed'},
];

function getSavedCreditExpiry(promoCode?: PromoCode) {
  if (promoCode?.creditExpiresAt) {
    return 'date';
  }
  return promoCode?.creditExpiresAfterMonths ? 'months' : 'never';
}

const codePattern = /^[\w-]+$/;

const durationOptions = apiDurationValues.map((_, index) => ({
  value: String(index + 1),
  label: index === 0 ? 'Once' : `${index + 1} Months`,
}));

function downloadCodesCsv(promoCodes: PromoCode[], prefix: string) {
  const csv = ['code', ...promoCodes.map(promoCode => promoCode.code)].join('\n');
  const blob = new Blob([csv], {type: 'text/csv'});
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = `promo-codes-${prefix}.csv`;
  link.click();
  URL.revokeObjectURL(url);
}

export function AddPromoCodeModal({
  Body,
  Header,
  Footer,
  promoCode,
  onSubmit,
  closeModal,
}: Props) {
  const navigate = useNavigate();
  const savedDurationIndex = apiDurationValues.indexOf(promoCode?.duration ?? '');
  const mutation = useMutation({
    mutationFn: (values: z.infer<typeof promoCodeSchema>) => {
      const {
        amount,
        trialDays,
        duration,
        isTrialPromo,
        setExpiration,
        isBatch,
        code,
        codePrefix,
        count,
        creditExpiry,
        creditExpiresAt,
        creditExpiresAfterMonths,
        ...otherValues
      } = values;
      const isOneTimeCredit = !isTrialPromo && duration === ONE_TIME_DURATION;
      return fetchMutation<PromoCode | PromoCode[]>({
        url: promoCode
          ? getApiUrl('/promocodes/$code/', {path: {code: promoCode.code}})
          : getApiUrl('/promocodes/'),
        method: promoCode ? 'PUT' : 'POST',
        data: {
          ...otherValues,
          ...(isBatch ? {codePrefix, count: String(count)} : {code}),
          ...(promoCode ? (isTrialPromo ? {amount: null} : {trialDays: null}) : {}),
          ...(isTrialPromo ? {trialDays: String(trialDays)} : {amount: String(amount)}),
          ...(!isTrialPromo && {duration}),
          creditExpiresAt:
            isOneTimeCredit && creditExpiry === 'date' ? creditExpiresAt : null,
          creditExpiresAfterMonths:
            isOneTimeCredit && creditExpiry === 'months'
              ? String(creditExpiresAfterMonths)
              : null,
          maxClaims: String(values.maxClaims),
          dateExpires: setExpiration && values.dateExpires ? values.dateExpires : null,
        },
      });
    },
    onSuccess: (result, values) => {
      if (Array.isArray(result)) {
        downloadCodesCsv(result, values.codePrefix);
        toast.success(`Created ${result.length} promo codes.`);
        closeModal();
        return;
      }
      onSubmit?.(result);
      if (promoCode) {
        closeModal();
      } else {
        navigate(`/_admin/promocodes/${result.code}/`);
      }
    },
    onError: error => {
      if (error instanceof RequestError) {
        const hasFieldErrors = setFieldErrors(
          form,
          requestErrorToFieldErrors(error, form.state.values)
        );
        const response = error.responseJSON;
        const nonFieldErrors = response?.non_field_errors ?? response?.nonFieldErrors;
        if (Array.isArray(nonFieldErrors) && nonFieldErrors.length > 0) {
          toast.error(nonFieldErrors.join(' '));
          return;
        }
        if (hasFieldErrors) {
          return;
        }
        if (typeof response?.detail === 'string') {
          toast.error(response.detail);
          return;
        }
      }
      toast.error('Unable to save promo code.');
    },
  });
  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues: {
      isBatch: false,
      code: promoCode?.code ?? '',
      codePrefix: '',
      count: null as number | null,
      campaign: promoCode?.campaign ?? '',
      isTrialPromo: Boolean(promoCode?.trialDays),
      duration:
        savedDurationIndex === -1
          ? (promoCode?.duration ?? '1')
          : String(savedDurationIndex + 1),
      amount: promoCode?.amount ? Number(promoCode.amount) : null,
      creditExpiry: getSavedCreditExpiry(promoCode) as z.infer<
        typeof promoCodeSchema
      >['creditExpiry'],
      creditExpiresAt: promoCode?.creditExpiresAt ?? '',
      creditExpiresAfterMonths: promoCode?.creditExpiresAfterMonths ?? null,
      trialDays: promoCode?.trialDays || null,
      maxClaims: promoCode?.maxClaims ?? null,
      newOnly: promoCode?.newOnly ?? false,
      setExpiration: Boolean(promoCode?.dateExpires),
      dateExpires: promoCode?.dateExpires?.slice(0, 16) ?? '',
    },
    validators: {onDynamic: promoCodeSchema},
    onSubmit: ({value}) =>
      mutation.mutateAsync(promoCodeSchema.parse(value)).catch(() => {}),
  });

  return (
    <form.AppForm form={form}>
      <Header title={promoCode ? `Edit ${promoCode.code}` : 'Add New Promo Code'} />
      <Body>
        <Stack gap="lg">
          {!promoCode && (
            <form.AppField name="isBatch">
              {field => (
                <field.Layout.Row label="Create a batch of codes?">
                  <field.Switch
                    checked={field.state.value}
                    onChange={field.handleChange}
                  />
                </field.Layout.Row>
              )}
            </form.AppField>
          )}
          <form.Subscribe selector={state => state.values.isBatch}>
            {isBatch =>
              isBatch ? (
                <Fragment>
                  <form.AppField
                    name="codePrefix"
                    validators={{
                      onDynamic: z
                        .string()
                        .min(1, 'Code prefix is required')
                        .max(32, 'Code prefix must be at most 32 characters')
                        .regex(
                          codePattern,
                          'Only letters, numbers, hyphens, and underscores are allowed'
                        ),
                    }}
                  >
                    {field => (
                      <field.Layout.Stack
                        label="Code Prefix"
                        hintText="Each code is this prefix followed by 8 random letters and numbers. Alphanumeric, hyphens, and underscores allowed."
                        required
                      >
                        <field.Input
                          value={field.state.value}
                          onChange={field.handleChange}
                          placeholder="e.g. PYCON-"
                        />
                      </field.Layout.Stack>
                    )}
                  </form.AppField>
                  <form.AppField
                    name="count"
                    validators={{
                      onDynamic: z
                        .number()
                        .int('Count must be a whole number')
                        .min(1, 'Count must be at least 1')
                        .max(MAX_BATCH_COUNT, `Count must be at most ${MAX_BATCH_COUNT}`)
                        .nullable()
                        .refine(value => value !== null, 'Count is required'),
                    }}
                  >
                    {field => (
                      <field.Layout.Stack
                        label="Count"
                        hintText={`How many codes to create, up to ${MAX_BATCH_COUNT}. A CSV of the codes downloads once they are created.`}
                        required
                      >
                        <field.Number
                          min={1}
                          max={MAX_BATCH_COUNT}
                          step={1}
                          value={field.state.value}
                          onChange={field.handleChange}
                        />
                      </field.Layout.Stack>
                    )}
                  </form.AppField>
                </Fragment>
              ) : (
                <form.AppField
                  name="code"
                  validators={{
                    onDynamic: z.string().min(5, 'Code must be at least 5 characters'),
                  }}
                >
                  {field => (
                    <field.Layout.Stack
                      label="Code (ID)"
                      hintText="A unique identifier for this promo code. Case-insensitive. Alphanumeric, hyphens, and underscores allowed. Must be at least 5 characters."
                      required
                    >
                      <field.Input
                        value={field.state.value}
                        onChange={field.handleChange}
                        disabled={!!promoCode}
                        placeholder="e.g. mysecretcode79"
                      />
                    </field.Layout.Stack>
                  )}
                </form.AppField>
              )
            }
          </form.Subscribe>
          <form.AppField name="campaign">
            {field => (
              <field.Layout.Stack
                label="Campaign"
                hintText="An optional campaign identifier for this promo code."
              >
                <field.Input
                  value={field.state.value}
                  onChange={field.handleChange}
                  placeholder="e.g. pycon"
                />
              </field.Layout.Stack>
            )}
          </form.AppField>
          <form.AppField name="isTrialPromo">
            {field => (
              <field.Layout.Row label="Create trial promo code?">
                <field.Switch checked={field.state.value} onChange={field.handleChange} />
              </field.Layout.Row>
            )}
          </form.AppField>
          <form.Subscribe selector={state => state.values.isTrialPromo}>
            {isTrialPromo =>
              isTrialPromo ? (
                <form.AppField
                  name="trialDays"
                  validators={{
                    onDynamic: z
                      .number()
                      .int('Trial Days must be a positive whole number')
                      .positive('Trial Days must be a positive whole number')
                      .nullable()
                      .refine(value => value !== null, 'Trial Days is required'),
                  }}
                >
                  {field => (
                    <field.Layout.Stack label="Trial Days" required>
                      <field.Number
                        min={1}
                        step={1}
                        value={field.state.value}
                        onChange={field.handleChange}
                        placeholder="e.g. 30"
                      />
                    </field.Layout.Stack>
                  )}
                </form.AppField>
              ) : (
                <Fragment>
                  <form.AppField
                    name="amount"
                    validators={{
                      onDynamic: z
                        .number()
                        .positive('Amount must be greater than zero')
                        .nullable()
                        .refine(value => value !== null, 'Amount is required'),
                    }}
                  >
                    {field => (
                      <field.Layout.Stack label="Amount" required>
                        <field.Number
                          step="any"
                          value={field.state.value}
                          onChange={field.handleChange}
                          placeholder="e.g. 29 or 99.99"
                        />
                      </field.Layout.Stack>
                    )}
                  </form.AppField>
                  <form.AppField name="duration">
                    {field => (
                      <field.Layout.Stack
                        label="How many times will this repeat?"
                        required
                      >
                        <field.Select
                          value={field.state.value}
                          onChange={field.handleChange}
                          options={durationOptions}
                        />
                      </field.Layout.Stack>
                    )}
                  </form.AppField>
                  <form.Subscribe selector={state => state.values.duration}>
                    {duration =>
                      duration === ONE_TIME_DURATION && (
                        <form.AppField name="creditExpiry">
                          {field => (
                            <field.Layout.Stack label="When will this expire?" required>
                              <field.Select
                                value={field.state.value}
                                onChange={field.handleChange}
                                options={creditExpiryOptions}
                              />
                            </field.Layout.Stack>
                          )}
                        </form.AppField>
                      )
                    }
                  </form.Subscribe>
                  <form.Subscribe
                    selector={state =>
                      state.values.duration === ONE_TIME_DURATION
                        ? state.values.creditExpiry
                        : 'never'
                    }
                  >
                    {creditExpiry => {
                      if (creditExpiry === 'date') {
                        return (
                          <form.AppField
                            name="creditExpiresAt"
                            validators={{
                              onDynamic: z.string().min(1, 'Expiration date is required'),
                            }}
                          >
                            {field => (
                              <field.Layout.Stack
                                label="Expiration date"
                                hintText="The credit can be used until the end of the day before (UTC)."
                                required
                              >
                                <field.Input
                                  type="date"
                                  value={field.state.value}
                                  onChange={field.handleChange}
                                />
                              </field.Layout.Stack>
                            )}
                          </form.AppField>
                        );
                      }
                      if (creditExpiry === 'months') {
                        return (
                          <form.AppField
                            name="creditExpiresAfterMonths"
                            validators={{
                              onDynamic: z
                                .number()
                                .int('Months must be a whole number')
                                .min(1, 'Months must be at least 1')
                                .max(
                                  MAX_CREDIT_EXPIRY_MONTHS,
                                  `Months must be at most ${MAX_CREDIT_EXPIRY_MONTHS}`
                                )
                                .nullable()
                                .refine(value => value !== null, 'Months is required'),
                            }}
                          >
                            {field => (
                              <field.Layout.Stack label="Months" required>
                                <field.Number
                                  min={1}
                                  max={MAX_CREDIT_EXPIRY_MONTHS}
                                  step={1}
                                  value={field.state.value}
                                  onChange={field.handleChange}
                                />
                              </field.Layout.Stack>
                            )}
                          </form.AppField>
                        );
                      }
                      return null;
                    }}
                  </form.Subscribe>
                </Fragment>
              )
            }
          </form.Subscribe>
          <form.AppField name="maxClaims">
            {field => (
              <field.Layout.Stack
                label="Max claims"
                hintText="The maximum number of accounts which can claim each code."
                required
              >
                <field.Number
                  min={1}
                  step={1}
                  value={field.state.value}
                  onChange={field.handleChange}
                />
              </field.Layout.Stack>
            )}
          </form.AppField>
          <form.AppField name="newOnly">
            {field => (
              <field.Layout.Row label="Only allow this code to be applied to new accounts.">
                <field.Switch checked={field.state.value} onChange={field.handleChange} />
              </field.Layout.Row>
            )}
          </form.AppField>
          <form.AppField name="setExpiration">
            {field => (
              <field.Layout.Row label="Set an expiration date for the promo code?">
                <field.Switch checked={field.state.value} onChange={field.handleChange} />
              </field.Layout.Row>
            )}
          </form.AppField>
          <form.Subscribe selector={state => state.values.setExpiration}>
            {setExpiration =>
              setExpiration && (
                <form.AppField name="dateExpires">
                  {field => (
                    <field.Layout.Stack
                      label="Date Expires"
                      hintText="Optional date the promotion will no longer be valid after."
                    >
                      <field.Input
                        type="datetime-local"
                        value={field.state.value}
                        onChange={field.handleChange}
                      />
                    </field.Layout.Stack>
                  )}
                </form.AppField>
              )
            }
          </form.Subscribe>
        </Stack>
      </Body>
      <Footer>
        <Button onClick={closeModal}>Cancel</Button>
        <form.SubmitButton>{promoCode ? 'Update' : 'Create'}</form.SubmitButton>
      </Footer>
    </form.AppForm>
  );
}
