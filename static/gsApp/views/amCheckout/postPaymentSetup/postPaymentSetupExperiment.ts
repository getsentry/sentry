import type {Organization} from 'sentry/types/organization';

export const POST_PAYMENT_SETUP_EXPERIMENT = 'post-payment-setup-experiment';

export function getPostPaymentSetupUrl(organization: Organization) {
  return `/checkout/${organization.slug}/setup/`;
}
