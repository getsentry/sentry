import type {DataCategory} from 'sentry/types/core';
import type {Organization} from 'sentry/types/organization';

import type {Reservations} from 'getsentry/components/upgradeNowModal/types';
import type {
  BillingConfig,
  Invoice,
  OnDemandBudgets,
  Plan,
  PreviewData,
  Subscription,
} from 'getsentry/types';

type BaseCheckoutData = {
  plan: string;
  applyNow?: boolean;
  onDemandBudget?: OnDemandBudgets;
  onDemandMaxSpend?: number;
};

export type CheckoutFormData = BaseCheckoutData & {
  reserved: Partial<Record<DataCategory, number>>;
};

export type CheckoutAPIData = BaseCheckoutData & {
  paymentIntent?: string;
  previewToken?: string;
  referrer?: string;
} & Partial<Reservations>;

export type CheckoutSubmitResult = {
  nextQueryParams: string[];
  /**
   * The subscription as it was before this checkout changed it.
   */
  previousSubscription: Subscription;
  invoice?: Invoice;
  previewData?: PreviewData;
};

export type StepProps = {
  activePlan: Plan;
  billingConfig: BillingConfig;
  formData: CheckoutFormData;
  onUpdate: (data: any) => void;
  organization: Organization;
  stepNumber: number;
  subscription: Subscription;
  referrer?: string;
};

export type PlanContent = {
  description: React.ReactNode;
  features: Record<string, React.ReactNode>;
  hasMoreLink?: boolean;
};
