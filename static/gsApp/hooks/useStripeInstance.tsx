import {useEffect, useState} from 'react';
import {loadStripe, type Stripe} from '@stripe/stripe-js';
import {useStore} from 'zustand';

import {ConfigStore} from 'sentry/stores/configStore';
import {useOrganization} from 'sentry/utils/useOrganization';

import {SubscriptionStore} from 'getsentry/stores/subscriptionStore';

/**
 * The Stripe.js key of the Stripe account the organization is billed through.
 * An organization an admin moved to the test account gets that account's key;
 * every other one uses the key in the client config.
 */
export function useStripePublishKey(): string {
  const organization = useOrganization({allowNull: true});
  const subscriptionKey = useStore(SubscriptionStore, state =>
    organization ? state[organization.slug]?.stripePublishKey : undefined
  );
  return subscriptionKey ?? ConfigStore.get('getsentry.stripePublishKey')!;
}

/**
 * Custom hook to load and manage a Stripe instance
 * Encapsulates the loading pattern used across checkout components
 */
export function useStripeInstance() {
  const publishKey = useStripePublishKey();
  const [loaded, setLoaded] = useState<{publishKey: string; stripe: Stripe | null}>();

  useEffect(() => {
    let cancelled = false;
    loadStripe(publishKey).then(stripe => {
      if (!cancelled) {
        setLoaded({publishKey, stripe});
      }
    });
    return () => {
      cancelled = true;
    };
  }, [publishKey]);

  // Never hand back an instance of another account while the right one loads.
  if (!loaded || loaded.publishKey !== publishKey) {
    return null;
  }
  return loaded.stripe;
}
