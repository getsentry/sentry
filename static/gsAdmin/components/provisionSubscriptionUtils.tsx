import {CPE_MULTIPLIER_TO_CENTS, MONTHLY} from 'getsentry/constants';
import type {BillingConfig, Plan, Subscription} from 'getsentry/types';
import {hasPerformance} from 'getsentry/utils/billing';

export const CPE_DECIMAL_PRECISION = 8;

export const SOFT_CAP_TYPE_OPTIONS = [
  {value: 'ON_DEMAND', label: 'On Demand'},
  {value: 'TRUE_FORWARD', label: 'True Forward'},
];

/**
 * The plan id without its billing interval, so the monthly and annual variants
 * of a plan match: the package uid for billing platform plans (`<uuid>-12`),
 * the base plan for legacy plans (`am3_business_ent_auf`).
 */
function getIntervalAgnosticPlanId(planId: string): string {
  return planId.replace(/(-\d+|_auf|_ac)$/, '');
}

/**
 * Plans the form can provision, keyed by id: monthly enterprise plans with
 * performance. Legacy errors-only enterprise plans (e1, mm2) can no longer be
 * provisioned.
 */
export function getProvisionablePlans(
  billingConfig: BillingConfig | null
): Record<string, Plan> {
  if (!billingConfig) {
    return {};
  }
  return billingConfig.planList.reduce<Record<string, Plan>>((acc, plan) => {
    if (plan.isEnterprise && hasPerformance(plan) && plan.billingInterval === MONTHLY) {
      acc[plan.id] = plan;
    }
    return acc;
  }, {});
}

/**
 * The provisionable plan the subscription is already on, at either interval.
 */
export function findExistingPlanId(
  provisionablePlans: Record<string, Plan>,
  subscription: Subscription
): string | undefined {
  return Object.keys(provisionablePlans).find(
    planId =>
      getIntervalAgnosticPlanId(planId) === getIntervalAgnosticPlanId(subscription.plan)
  );
}

/**
 * The form's value for the PAYG max spend setting of the subscription.
 */
export function getOnDemandInvoicedManual(
  subscription: Subscription
): string | null | undefined {
  if (subscription.onDemandInvoicedManual) {
    return subscription.onDemandBudgets?.budgetMode.toString().toUpperCase();
  }
  return subscription.onDemandInvoicedManual === null ? null : 'DISABLE';
}

/**
 * Convert cents to dollars
 * @param cents - cents to convert
 * @returns dollars
 */
export function toDollars(cents: number, decimals?: number): number;
export function toDollars(
  cents: number | null | undefined,
  decimals?: number
): number | null | undefined;
export function toDollars(cents: number | null | undefined, decimals = 0) {
  if (typeof cents !== 'number') {
    return cents;
  }
  return parseFloat((cents / 100).toFixed(decimals));
}

/**
 * Convert cents to annual dollars
 * @param cents - cents to convert
 * @param billingInterval - billing interval
 * @returns annual dollars
 */
export function toAnnualDollars(
  cents: number | null | undefined,
  billingInterval: string | null | undefined
) {
  if (typeof cents !== 'number') {
    return cents;
  }
  if (billingInterval === 'monthly') {
    return toDollars(cents * 12);
  }
  return toDollars(cents);
}

/**
 * Convert dollars to 0.000001 cents
 * @param dollars - dollars to convert
 * @returns dollars in units of 0.000001 cents
 */
export function toCpeCents(dollars: number): number;
export function toCpeCents(dollars: number | null | undefined): number | null | undefined;
export function toCpeCents(dollars: number | null | undefined) {
  if (typeof dollars !== 'number') {
    return dollars;
  }
  return parseInt(((dollars * 100) / CPE_MULTIPLIER_TO_CENTS).toFixed(0), 10);
}

/**
 * Convert 0.000001 cents to dollars, the inverse of `toCpeCents`
 */
export function fromCpeCents(cpeCents: number | null | undefined) {
  if (typeof cpeCents !== 'number') {
    return cpeCents;
  }
  return parseFloat(
    ((cpeCents * CPE_MULTIPLIER_TO_CENTS) / 100).toFixed(CPE_DECIMAL_PRECISION)
  );
}

export function toCents(dollars: number): number;
export function toCents(dollars: number | null | undefined): number | null | undefined;
export function toCents(dollars: number | null | undefined) {
  if (typeof dollars !== 'number') {
    return dollars;
  }
  return parseFloat((dollars * 100).toFixed(0));
}

/**
 * Minimal field wrapper that replicates the deprecated FormField's DOM structure.
 * Renders: label[htmlFor] -> input[id] association for accessibility.
 */
export function FormFieldWrapper({
  label,
  name,
  help,
  children,
}: {
  children: React.ReactNode;
  label: string;
  name: string;
  help?: string;
}) {
  return (
    <div className="control-group">
      <div className="controls">
        <label htmlFor={`id-${name}`} className="control-label">
          {label}
        </label>
        {children}
        {help ? <p className="help-block">{help}</p> : null}
      </div>
    </div>
  );
}

/**
 * Select field wrapper - does NOT use htmlFor since react-select has its own
 * labeling via aria-label on the internal input.
 */
export function SelectFieldWrapper({
  label,
  name,
  help,
  children,
}: {
  children: React.ReactNode;
  label: string;
  name: string;
  help?: string;
}) {
  return (
    <div className="control-group">
      <div className="controls">
        <label htmlFor={`id-${name}`} className="control-label">
          {label}
        </label>
        {children}
        {help ? <p className="help-block">{help}</p> : null}
      </div>
    </div>
  );
}
