import type {ComponentType} from 'react';
import {IconGraph} from '@sentry/icons/graph';
import {IconMegaphone} from '@sentry/icons/megaphone';
import {IconProfiling} from '@sentry/icons/profiling';
import {IconSpan} from '@sentry/icons/span';
import type {SVGIconProps} from '@sentry/icons/svgIcon';
import {IconTerminal} from '@sentry/icons/terminal';
import {IconTimer} from '@sentry/icons/timer';
import {IconWarning} from '@sentry/icons/warning';

import {ProductSolution} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {platformProductAvailability} from 'sentry/components/onboarding/productSelection';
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

interface ProductInfo {
  description: string;
  icon: ComponentType<SVGIconProps>;
  label: string;
}

const PRODUCT_INFO: Record<ChecklistProduct, ProductInfo> = {
  [ProductSolution.ERROR_MONITORING]: {
    label: t('Errors'),
    description: t('Every unhandled exception, with stack traces'),
    icon: IconWarning,
  },
  [ProductSolution.PERFORMANCE_MONITORING]: {
    label: t('Tracing'),
    description: t('Slow pages, requests, database queries and agent conversations'),
    icon: IconSpan,
  },
  [ProductSolution.LOGS]: {
    label: t('Logs'),
    description: t('Searchable logs, linked to errors and traces'),
    icon: IconTerminal,
  },
  [ProductSolution.SESSION_REPLAY]: {
    label: t('Session Replay'),
    description: t('Watch real user sessions to see what went wrong'),
    icon: IconTimer,
  },
  [ProductSolution.PROFILING]: {
    label: t('Profiling'),
    description: t('The functions and lines of code that slow your app down'),
    icon: IconProfiling,
  },
  [ProductSolution.METRICS]: {
    label: t('Metrics'),
    description: t('Counts, gauges and distributions over time, linked to traces'),
    icon: IconGraph,
  },
  'user-feedback': {
    label: t('User Feedback'),
    description: t('Reports from your users, with the replay and errors around them'),
    icon: IconMegaphone,
  },
};

export function getProductInfo(product: ChecklistProduct): ProductInfo {
  return PRODUCT_INFO[product];
}

export function getProductLabel(product: ChecklistProduct): string {
  return PRODUCT_INFO[product].label;
}
