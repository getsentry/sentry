import {initializeBundleMetrics} from 'getsentry/initializeBundleMetrics';
import {registerGsAppOverrides} from 'getsentry/registerOverrides';
import {registerSubscriptionScopeTags} from 'getsentry/registerSubscriptionScopeTags';

// Everything getsentry runs at boot is behind this one module. Imported
// separately, each of the three gets an async chunk of its own, and the two
// small ones then carry copies of modules the large one shares with the app.

/**
 * getsentry augments Sentry's application through overrides, which Sentry
 * looks up at the places it can be extended. Registering them is what
 * initializes all getsentry functionality.
 */
export function registerGsApp() {
  registerGsAppOverrides();
  registerSubscriptionScopeTags();
}

export {initializeBundleMetrics};
