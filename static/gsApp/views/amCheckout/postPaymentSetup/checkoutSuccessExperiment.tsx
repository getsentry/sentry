import {Fragment} from 'react';

import {useExperiment} from 'sentry/utils/useExperiment';
import {useIsSentryEmployee} from 'sentry/utils/useIsSentryEmployee';
import {useOrganization} from 'sentry/utils/useOrganization';

import type {Subscription} from 'getsentry/types';
import {isFirstPaidUpgrade} from 'getsentry/utils/billing';
import {CheckoutSuccessViewTracker} from 'getsentry/views/amCheckout/checkoutSuccessAnalytics';
import {
  CheckoutSuccess,
  CheckoutSuccessFeedbackButton,
  EditPlanButton,
  type CheckoutSuccessProps,
} from 'getsentry/views/amCheckout/components/checkoutSuccess';
import {
  CheckoutSuccessHeader,
  CheckoutSuccessLayout,
} from 'getsentry/views/amCheckout/components/checkoutSuccessLayout';

import {PostPaymentHeader} from './postPaymentHeader';
import {
  POST_PAYMENT_SETUP_EXPERIMENT,
  POST_PAYMENT_SETUP_EXPOSURE_ENABLED,
} from './postPaymentSetupExperiment';
import {PostPaymentWelcome} from './postPaymentWelcome';

interface CheckoutSuccessExperimentProps extends CheckoutSuccessProps {
  previousSubscription: Subscription;
}

export function CheckoutSuccessExperiment({
  previousSubscription,
  ...checkoutSuccessProps
}: CheckoutSuccessExperimentProps) {
  const {basePlan, invoice, previewData} = checkoutSuccessProps;
  const isSentryEmployee = useIsSentryEmployee();
  const organization = useOrganization();

  // Eligibility comes before the flag, so only orgs that can see either arm are exposed.
  // Staff still see their arm, so the team can test it, but are never counted.
  const isEligible =
    !!invoice && isFirstPaidUpgrade({previousSubscription, plan: basePlan});
  const {inExperiment} = useExperiment({
    feature: POST_PAYMENT_SETUP_EXPERIMENT,
    reportExposure:
      POST_PAYMENT_SETUP_EXPOSURE_ENABLED && isEligible && !isSentryEmployee,
  });

  return (
    <Fragment>
      <CheckoutSuccessViewTracker
        // useExperiment falls back to 'control' without an assignment; send none instead.
        arm={organization.experiments?.[POST_PAYMENT_SETUP_EXPERIMENT]}
        isEligible={isEligible}
        isImmediateCharge={!!invoice}
        plan={basePlan}
        previousSubscription={previousSubscription}
      />
      {/* Eligible orgs always have a plan; checking it narrows the type for the welcome text. */}
      {basePlan && isEligible && inExperiment ? (
        <CheckoutSuccessLayout
          background="primary"
          header={
            <PostPaymentHeader
              actions={
                <Fragment>
                  <CheckoutSuccessFeedbackButton />
                  <EditPlanButton />
                </Fragment>
              }
            />
          }
        >
          <PostPaymentWelcome
            basePlan={basePlan}
            invoice={invoice}
            previewData={previewData}
          />
        </CheckoutSuccessLayout>
      ) : (
        <CheckoutSuccessLayout header={<CheckoutSuccessHeader />}>
          <CheckoutSuccess {...checkoutSuccessProps} />
        </CheckoutSuccessLayout>
      )}
    </Fragment>
  );
}
