import {useCallback, useEffect, useState} from 'react';
import {AddressElement, useElements, useStripe} from '@stripe/react-stripe-js';
import type {StripeAddressElementChangeEvent} from '@stripe/stripe-js';
import {useMutation} from '@tanstack/react-query';
import {useQueryState} from 'nuqs';
import {z} from 'zod';

import {Alert} from '@sentry/scraps/alert';
import {Button} from '@sentry/scraps/button';
import {
  defaultFormOptions,
  setFieldErrors,
  useScrapsForm,
  useStore,
} from '@sentry/scraps/form';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';

import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {t, tct} from 'sentry/locale';
import {ConfigStore} from 'sentry/stores/configStore';
import type {Organization} from 'sentry/types/organization';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {defined} from 'sentry/utils/defined';
import {fetchMutation} from 'sentry/utils/queryClient';
import {getRequestErrorUserMessage} from 'sentry/utils/requestError/getRequestErrorUserMessage';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {requestErrorToFieldErrors} from 'sentry/utils/requestError/requestErrorToFieldErrors';

import {StripeWrapper} from 'getsentry/components/stripeWrapper';
import type {BillingDetails} from 'getsentry/types';
import {countryCodes} from 'getsentry/utils/ISO3166codes';
import {
  countryHasRegionChoices,
  countryHasSalesTax,
  getRegionChoiceCode,
  getTaxFieldInfo,
} from 'getsentry/utils/salesTax';
import type {GetsentryEventKey} from 'getsentry/utils/trackGetsentryAnalytics';
import {trackGetsentryAnalytics} from 'getsentry/utils/trackGetsentryAnalytics';

const ALLOWED_COUNTRIES = countryCodes.map(({code}) => code).filter(defined);

const GOOGLE_MAPS_API_KEY = ConfigStore.get('getsentry.googleMapsApiKey');

const schema = z.object({
  billingEmail: z.email({error: t('Enter a valid email address')}).or(z.literal('')),
  taxNumber: z.string(),
  address: z.object({
    companyName: z.string().nullable(),
    addressLine1: z.string(),
    addressLine2: z.string().nullable(),
    city: z.string().nullable(),
    region: z.string().nullable(),
    postalCode: z.string().nullable(),
    countryCode: z.string(),
  }),
});

type BillingDetailsPayload = Omit<BillingDetails, 'addressType' | 'displayAddress'>;

type Props = {
  onSubmitSuccess: (data: BillingDetails) => void;
  organization: Organization;
  /**
   * Analytics event to track on form submission.
   */
  analyticsEvent?: GetsentryEventKey;
  /**
   * Initial form data.
   */
  initialData?: BillingDetails;
  onCancel?: () => void;
  onSubmitError?: (error: Error) => void;
};

/**
 * Billing details form to be rendered inside a panel. This is
 * used in checkout, legal & compliance, and subscription settings.
 */
export function BillingDetailsForm(props: Props) {
  if (!props.organization.access.includes('org:billing')) {
    return null;
  }

  return (
    <StripeWrapper>
      <BillingDetailsFormContent {...props} />
    </StripeWrapper>
  );
}

function BillingDetailsFormContent({
  initialData,
  onSubmitError,
  onSubmitSuccess,
  organization,
  onCancel,
  analyticsEvent,
}: Props) {
  const elements = useElements();
  const stripe = useStripe();
  const [stripeIsLoading, setStripeIsLoading] = useState(true);
  const [stripeIsBlocked, setStripeIsBlocked] = useState(false);
  const [showTaxNumber, setShowTaxNumber] = useState(
    () => !!initialData?.taxNumber || countryHasSalesTax(initialData?.countryCode)
  );
  const [referrer] = useQueryState('referrer');

  const handleStripeLoadError = useCallback(() => {
    setStripeIsBlocked(true);
    setStripeIsLoading(false);
  }, []);

  const handleStripeLoadSuccess = useCallback(() => {
    setStripeIsLoading(false);
  }, []);

  // Check if Stripe loaded properly
  useEffect(() => {
    const timeoutId = setTimeout(() => {
      if (!stripe || !elements) {
        handleStripeLoadError();
      } else {
        handleStripeLoadSuccess();
      }
    }, 10000); // 10 second timeout

    return () => clearTimeout(timeoutId);
  }, [stripe, elements, handleStripeLoadError, handleStripeLoadSuccess]);

  const mutation = useMutation({
    mutationFn: (data: BillingDetailsPayload) =>
      fetchMutation<BillingDetails>({
        url: getApiUrl('/customers/$organizationIdOrSlug/billing-details/', {
          path: {organizationIdOrSlug: organization.slug},
        }),
        method: 'PUT',
        data: {
          ...data,
          // Clear the tax number and region on save instead of on change, so
          // they come back if the user picks another country by mistake.
          taxNumber: countryHasSalesTax(data.countryCode) ? data.taxNumber : null,
          region: getRegionChoiceCode(data.countryCode, data.region) ?? null,
        },
      }),
    onSuccess: data => {
      if (analyticsEvent) {
        trackGetsentryAnalytics(analyticsEvent, {
          organization,
          isStripeComponent: true,
          referrer: referrer || undefined,
        });
      }
      onSubmitSuccess(data);
    },
    onError: error => {
      const handled =
        error instanceof RequestError &&
        setFieldErrors(form, requestErrorToFieldErrors(error, form.state.values));

      if (onSubmitError) {
        onSubmitError(error);
        return;
      }

      if (!handled) {
        toast.error(
          getRequestErrorUserMessage(error, t('Unable to save your business address.'))
        );
      }
    },
  });

  const defaultValues: z.input<typeof schema> = {
    billingEmail: initialData?.billingEmail ?? '',
    taxNumber: initialData?.taxNumber ?? '',
    address: {
      companyName: initialData?.companyName ?? null,
      addressLine1: initialData?.addressLine1 ?? '',
      addressLine2: initialData?.addressLine2 ?? null,
      city: initialData?.city ?? null,
      region: countryHasRegionChoices(initialData?.countryCode)
        ? (getRegionChoiceCode(initialData?.countryCode, initialData?.region) ?? null)
        : (initialData?.region ?? null),
      postalCode: initialData?.postalCode ?? null,
      // The Stripe address element shows the US when no country is saved yet
      countryCode: initialData?.countryCode ?? 'US',
    },
  };

  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues,
    validators: {onDynamic: schema},
    onSubmit: ({value}) =>
      mutation
        .mutateAsync({
          ...value.address,
          billingEmail: value.billingEmail || null,
          taxNumber: value.taxNumber || null,
        })
        .catch(() => {}),
  });

  const countryCode = useStore(form.store, state => state.values.address.countryCode);
  const taxFieldInfo = getTaxFieldInfo(countryCode);

  return (
    <form.AppForm form={form}>
      <Stack gap="xl">
        {stripeIsLoading && <LoadingIndicator />}
        {!stripeIsLoading && !stripeIsBlocked && (
          <form.AppField name="billingEmail">
            {field => (
              <field.Layout.Stack
                label={t('Billing email')}
                hintText={t(
                  'If provided, all billing-related notifications will be sent to this address'
                )}
                variant="compact"
              >
                <field.Input
                  type="email"
                  value={field.state.value}
                  onChange={field.handleChange}
                  placeholder={t('name@example.com (optional)')}
                />
              </field.Layout.Stack>
            )}
          </form.AppField>
        )}
        <form.AppField
          name="address"
          validators={{
            onDynamic: schema.shape.address.extend({
              addressLine1: z.string().trim().min(1, t('Enter your business address')),
            }),
          }}
        >
          {field => (
            <field.Base>
              {() => (
                <Container flexGrow={1}>
                  {stripeIsBlocked ? (
                    <Alert variant="warning">
                      {t(
                        'To add or update your business address, you may need to disable any ad or tracker blocking extensions on this page and reload.'
                      )}
                    </Alert>
                  ) : (
                    <AddressElement
                      options={{
                        mode: 'billing',
                        autocomplete: GOOGLE_MAPS_API_KEY
                          ? {mode: 'google_maps_api', apiKey: GOOGLE_MAPS_API_KEY}
                          : {
                              mode: 'automatic', // if our key isn't available, see if we can use Stripe's
                            },
                        allowedCountries: ALLOWED_COUNTRIES,
                        fields: {phone: 'never'}, // don't show phone number field
                        defaultValues: {
                          name: initialData?.companyName,
                          address: {
                            line1: initialData?.addressLine1,
                            line2: initialData?.addressLine2,
                            city: initialData?.city,
                            state: initialData?.region,
                            postal_code: initialData?.postalCode,
                            country: initialData?.countryCode ?? 'US',
                          },
                        },
                        display: {name: 'organization'},
                      }}
                      onChange={(event: StripeAddressElementChangeEvent) => {
                        const {name, address} = event.value;
                        field.handleChange({
                          companyName: name,
                          addressLine1: address.line1,
                          addressLine2: address.line2,
                          city: address.city,
                          region: address.state,
                          postalCode: address.postal_code,
                          countryCode: address.country,
                        });
                        setShowTaxNumber(countryHasSalesTax(address.country));
                      }}
                      onReady={handleStripeLoadSuccess}
                      onLoadError={handleStripeLoadError}
                    />
                  )}
                </Container>
              )}
            </field.Base>
          )}
        </form.AppField>
        {showTaxNumber && !stripeIsLoading && !stripeIsBlocked && (
          // TODO: use Stripe's TaxIdElement when it's generally available
          <form.AppField name="taxNumber">
            {field => (
              <field.Layout.Stack
                label={taxFieldInfo.label}
                hintText={tct(
                  "Your company's [taxNumberName] will appear on all receipts. You may be subject to taxes depending on country specific tax policies.",
                  {taxNumberName: <Text bold>{taxFieldInfo.taxNumberName}</Text>}
                )}
                variant="compact"
              >
                <field.Input
                  value={field.state.value}
                  onChange={field.handleChange}
                  placeholder={taxFieldInfo.placeholder}
                />
              </field.Layout.Stack>
            )}
          </form.AppField>
        )}
        <Flex
          align="center"
          justify="end"
          gap="md"
          borderTopColor="secondary"
          paddingTop="lg"
        >
          {onCancel && <Button onClick={onCancel}>{t('Cancel')}</Button>}
          <form.SubmitButton>{t('Save Changes')}</form.SubmitButton>
        </Flex>
      </Stack>
    </form.AppForm>
  );
}
