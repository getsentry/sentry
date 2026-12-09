import {toast} from '@sentry/scraps/toast';

import {t} from 'sentry/locale';

import type {openSeerAutoTopUpModal} from 'getsentry/views/subscriptionPage/seerWallet/autoTopUpModal';

/**
 * Opens the Seer auto-reload modal without putting it, and the Stripe forms it
 * renders, in the bundle of whoever links to it.
 */
export async function openSeerAutoTopUpModalLazy(
  options: Parameters<typeof openSeerAutoTopUpModal>[0]
) {
  try {
    const mod =
      await import('getsentry/views/subscriptionPage/seerWallet/autoTopUpModal');
    mod.openSeerAutoTopUpModal(options);
  } catch {
    // Nothing else tells the user why their click or link did nothing
    toast.error(t('Unable to open the auto-reload settings. Please try again.'));
  }
}
