import type {DataCategory} from 'sentry/types/dataCategory';
import type {Organization} from 'sentry/types/organization';

import type {Reservations} from 'getsentry/components/upgradeNowModal/types';
import type {BillingConfig, OnDemandBudgets, Plan, Subscription} from 'getsentry/types';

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
