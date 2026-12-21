import {Fragment} from 'react';

import {LinkButton} from '@sentry/scraps/button';
import {Container} from '@sentry/scraps/layout';

import {Redirect} from 'sentry/components/redirect';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {t} from 'sentry/locale';
import {useExperiment} from 'sentry/utils/useExperiment';
import {useOrganization} from 'sentry/utils/useOrganization';

import {
  goToIssuesButtonAnalytics,
  manageSubscriptionButtonAnalytics,
  PostPaymentSetupViewTracker,
} from 'getsentry/views/amCheckout/checkoutSuccessAnalytics';
import {CheckoutSuccessLayout} from 'getsentry/views/amCheckout/components/checkoutSuccessLayout';
import {getSubscriptionOverviewUrl} from 'getsentry/views/amCheckout/utils';

import {PostPaymentHeader} from './postPaymentHeader';
import {PostPaymentSetup} from './postPaymentSetup';
import {POST_PAYMENT_SETUP_EXPERIMENT} from './postPaymentSetupExperiment';

/**
 * The setup tasks for a new plan. The payment success screen links here in the
 * experiment's test arm, and assigns and exposes the org; this page only reads the flag.
 */
export default function PostPaymentSetupPage() {
  const organization = useOrganization();
  const {inExperiment} = useExperiment({
    feature: POST_PAYMENT_SETUP_EXPERIMENT,
    reportExposure: false,
  });
  const subscriptionUrl = getSubscriptionOverviewUrl(organization, []);

  if (!inExperiment) {
    return <Redirect to={subscriptionUrl} />;
  }

  return (
    <SentryDocumentTitle title={t('Set Up Your Plan')} orgSlug={organization.slug}>
      <PostPaymentSetupViewTracker />
      {/* The page's breakpoints measure this, as checkout's do, so the cards sit side by side. */}
      <Container containerType="inline-size">
        <CheckoutSuccessLayout
          background="primary"
          header={
            <PostPaymentHeader
              actions={
                <Fragment>
                  <LinkButton
                    variant="transparent"
                    to={subscriptionUrl}
                    {...manageSubscriptionButtonAnalytics}
                  >
                    {t('Manage subscription')}
                  </LinkButton>
                  <LinkButton
                    variant="transparent"
                    to={`/organizations/${organization.slug}/issues/`}
                    {...goToIssuesButtonAnalytics}
                  >
                    {t('Go to issues')}
                  </LinkButton>
                </Fragment>
              }
            />
          }
        >
          <PostPaymentSetup />
        </CheckoutSuccessLayout>
      </Container>
    </SentryDocumentTitle>
  );
}
