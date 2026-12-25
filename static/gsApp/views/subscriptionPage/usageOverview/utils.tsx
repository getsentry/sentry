import type {BillingMetricHistory} from 'getsentry/types';
import {isTokenBilledSeer} from 'getsentry/utils/billing';

/**
 * Token-billed Seer usage is broken down per feature on the Seer usage stats
 * page, so the usage overview doesn't list it as a product.
 */
export function isShownInUsageOverview(
  metricHistory: BillingMetricHistory | undefined
): boolean {
  return !isTokenBilledSeer(metricHistory);
}
