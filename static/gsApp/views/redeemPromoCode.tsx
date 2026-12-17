import {useMutation} from '@tanstack/react-query';
import {z} from 'zod';

import {defaultFormValidators, ScrapsForm, useScrapsForm} from '@sentry/scraps/form';
import {Flex} from '@sentry/scraps/layout';
import {toast} from '@sentry/scraps/toast';

import {fetchOrganizationDetails} from 'sentry/actionCreators/organization';
import {Client} from 'sentry/api';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {t} from 'sentry/locale';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {requestErrorToFieldErrors} from 'sentry/utils/requestError/requestErrorToFieldErrors';
import {useRouteAnalyticsParams} from 'sentry/utils/routeAnalytics/useRouteAnalyticsParams';
import {useOrganization} from 'sentry/utils/useOrganization';
import {SettingsPageHeader} from 'sentry/views/settings/components/settingsPageHeader';

import {SubscriptionContext} from 'getsentry/components/subscriptionContext';
import {SubscriptionLoadingFallback} from 'getsentry/components/subscriptionLoadingFallback';
import {useSubscription} from 'getsentry/hooks/useSubscription';
import {SubscriptionStore} from 'getsentry/stores/subscriptionStore';
import type {Subscription} from 'getsentry/types';
import {isDisabledByPartner} from 'getsentry/utils/partnerships';
import {SubscriptionPageContainer} from 'getsentry/views/subscriptionPage/components/subscriptionPageContainer';
import {PartnershipNote} from 'getsentry/views/subscriptionPage/partnershipNote';

const schema = z.object({code: z.string().min(1, t('Promotional code is required'))});

function RedeemPromoCode({subscription}: {subscription: Subscription}) {
  const organization = useOrganization();

  const {accountBalance} = subscription;
  const accountCredit =
    accountBalance < 0 ? Number((accountBalance / -100).toFixed(2)) : 0;
  useRouteAnalyticsParams({account_credit: accountCredit});

  const mutation = useMutation({
    mutationFn: (data: {code: string}) =>
      fetchMutation<{details?: string}>({
        url: getApiUrl('/customers/$organizationIdOrSlug/redeem-promo/', {
          path: {organizationIdOrSlug: organization.slug},
        }),
        method: 'PUT',
        data,
      }),
    onSuccess: resp => {
      const msg = resp?.details || t('Successfully applied credit to your organization');

      SubscriptionStore.loadData(organization.slug, null, {markStartedTrial: true});
      fetchOrganizationDetails(new Client(), organization.slug);
      toast.success(msg);
    },
  });

  const form = useScrapsForm({
    defaultValues: {code: ''},
    validators: defaultFormValidators(schema),
    onSubmit: ({value, createValidationError, formApi}) => {
      return mutation
        .mutateAsync(value)
        .then(() => formApi.reset())
        .catch(error => {
          if (error instanceof RequestError) {
            const fields = requestErrorToFieldErrors(error, value);
            if (fields) {
              return createValidationError({fields});
            }

            // Non-field errors can be camelcase or snake case.
            const nonFieldErrors =
              error.responseJSON?.non_field_errors || error.responseJSON?.nonFieldErrors;

            if (Array.isArray(nonFieldErrors) && nonFieldErrors.length) {
              toast.error(nonFieldErrors[0], {duration: 10000});
            }
          } else {
            toast.error(t('Unable to redeem promo code'));
          }
          return;
        });
    },
  });

  if (isDisabledByPartner(subscription)) {
    return (
      <SubscriptionPageContainer>
        <PartnershipNote subscription={subscription} />
      </SubscriptionPageContainer>
    );
  }
  return (
    <SubscriptionPageContainer>
      <SubscriptionContext>
        <SentryDocumentTitle title={t('Redeem Promo Code')} orgSlug={organization.slug} />
        <SettingsPageHeader title={t('Redeem Promotional Code')} />
        <div className="ref-redeem-code">
          <ScrapsForm form={form}>
            <form.FieldGroup title={t('Redeem Promotional Code')}>
              <form.Field name="code">
                {field => (
                  <field.Layout.Row
                    label={t('Promotional Code')}
                    hintText={t(
                      'Received a promotional code? Enter it here to apply credit to your organization.'
                    )}
                    required
                  >
                    <field.Input value={field.value} onChange={field.handleChange} />
                  </field.Layout.Row>
                )}
              </form.Field>
              <Flex align="center" justify="end">
                <form.SubmitButton>{t('Redeem')}</form.SubmitButton>
              </Flex>
            </form.FieldGroup>
          </ScrapsForm>
        </div>
      </SubscriptionContext>
    </SubscriptionPageContainer>
  );
}

export default function RedeemPromoCodeContainer() {
  const subscription = useSubscription();

  if (!subscription) {
    return <SubscriptionLoadingFallback />;
  }

  return <RedeemPromoCode subscription={subscription} />;
}
