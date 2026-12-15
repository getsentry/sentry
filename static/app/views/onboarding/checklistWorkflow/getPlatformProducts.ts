import {ProductSolution} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {platformProductAvailability} from 'sentry/components/onboarding/productSelection';
import {FALLBACK_FEATURE_META} from 'sentry/components/onboarding/scm/useScmFeatureMeta';
import {feedbackOnboardingPlatforms} from 'sentry/data/platformCategories';
import {PLATFORM_PRODUCT_INFO} from 'sentry/data/platformProductInfo.generated';
import {t} from 'sentry/locale';
import type {PlatformKey} from 'sentry/types/platform';

const CURATED_PRODUCTS: Partial<Record<PlatformKey, readonly ProductSolution[]>> =
  platformProductAvailability;

export type ChecklistProduct = ProductSolution | 'user-feedback';

/**
 * Error monitoring is always available. The curated availability map wins over
 * the generated wizard list, the same way the SCM feature step resolves them.
 * Feedback is not a ProductSolution, so it comes from its own platform list.
 */
export function getPlatformProducts(platform: PlatformKey): ChecklistProduct[] {
  const products: ChecklistProduct[] = [
    ProductSolution.ERROR_MONITORING,
    ...(CURATED_PRODUCTS[platform] ?? PLATFORM_PRODUCT_INFO[platform] ?? []),
  ];
  if (feedbackOnboardingPlatforms.includes(platform)) {
    products.push('user-feedback');
  }
  return [...new Set(products)];
}

export function getProductLabel(product: ChecklistProduct): string {
  return product === 'user-feedback'
    ? t('User Feedback')
    : FALLBACK_FEATURE_META[product].label;
}
