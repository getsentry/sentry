import './legacyTwitterBootstrap';

import type {Config} from 'sentry/types/system';
import {CAN_MARK} from 'sentry/utils/analytics';
import {stripNotificationTrackingParams} from 'sentry/utils/notificationTracking';

import {commonInitialization} from './commonInitialization';
import {initializeSdk} from './initializeSdk';
import {renderMain} from './renderMain';
import {renderOnDomReady} from './renderOnDomReady';
import {reportPreloadRequestMetrics} from './reportPreloadRequestMetrics';

export function initializeApp(config: Config) {
  initializeSdk(config);
  reportPreloadRequestMetrics();
  stripNotificationTrackingParams();
  // Initialize the config store after the SDK, so we can log errors to Sentry during config initialization if needed. N.B. This mutates the config slightly
  commonInitialization(config);

  // Used for operational metrics to determine that the application js
  // bundle was loaded by browser.
  if (CAN_MARK) {
    window.performance.mark('sentry-app-init');
  }
  renderOnDomReady(renderMain);
}
