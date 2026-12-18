import type {Organization} from 'sentry/types/organization';

export const POST_PAYMENT_SETUP_EXPERIMENT = 'post-payment-setup-experiment';

// Off until the customer rollout starts: while only the team has the flag, every
// customer is in control, and their exposures would skew the experiment.
export const POST_PAYMENT_SETUP_EXPOSURE_ENABLED = false;

export function getPostPaymentSetupUrl(organization: Organization) {
  return `/checkout/${organization.slug}/setup/`;
}
