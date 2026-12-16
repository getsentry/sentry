import {Fragment, memo, useCallback, useState} from 'react';
import {css} from '@emotion/react';
import styled from '@emotion/styled';

import {Input} from '@sentry/scraps/input';
import {Grid} from '@sentry/scraps/layout';
import type {ModalRenderProps} from '@sentry/scraps/modal';
import {openModal} from '@sentry/scraps/modal';
import {Select} from '@sentry/scraps/select';
import {Switch} from '@sentry/scraps/switch';
import {Heading} from '@sentry/scraps/text';

import {DATA_CATEGORY_INFO} from 'sentry/constants';
import {DataCategory} from 'sentry/types/core';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {toTitleCase} from 'sentry/utils/string/toTitleCase';
import {upperFirst} from 'sentry/utils/string/upperFirst';

import {prettyDate} from 'admin/utils';
import {
  CPE_MULTIPLIER_TO_CENTS,
  MONTHLY,
  RESERVED_BUDGET_QUOTA,
  UNLIMITED_RESERVED,
} from 'getsentry/constants';
import {
  ReservedBudgetCategoryType,
  type BillingConfig,
  type BillingMetricHistory,
  type Plan,
  type ReservedBudgetMetricHistory,
  type Subscription,
} from 'getsentry/types';
import {displayBudgetName, hasPerformance} from 'getsentry/utils/billing';
import {
  getCategoryInfoFromPlural,
  getPlanCategoryName,
  isByteCategory,
} from 'getsentry/utils/dataCategory';

const CPE_DECIMAL_PRECISION = 8;

/**
 * The plan id without its billing interval, so the monthly and annual variants
 * of a plan match: the package uid for billing platform plans (`<uuid>-12`),
 * the base plan for legacy plans (`am3_business_ent_auf`).
 */
function getIntervalAgnosticPlanId(planId: string): string {
  return planId.replace(/(-\d+|_auf|_ac)$/, '');
}

type Props = {
  billingConfig: BillingConfig | null;
  onSuccess: () => void;
  orgId: string;
  subscription: Subscription;
};

type ModalProps = ModalRenderProps & Props;

type ModalState = {
  data: any;
  // TODO(ts)
  effectiveAtDisabled: boolean;
  errorMessage: string | null;
  provisionablePlans: Record<string, Plan>;
};

/**
 * Convert cents to dollars
 * @param cents - cents to convert
 * @returns dollars
 */
function toDollars(cents: number | null | undefined, decimals = 0) {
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
function toAnnualDollars(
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
function toCpeCents(dollars: number | null | undefined) {
  if (typeof dollars !== 'number') {
    return dollars;
  }
  return parseInt(((dollars * 100) / CPE_MULTIPLIER_TO_CENTS).toFixed(0), 10);
}

function toCents(dollars: number | null | undefined) {
  if (typeof dollars !== 'number') {
    return dollars;
  }
  return parseFloat((dollars * 100).toFixed(0));
}

/**
 * Minimal field wrapper that replicates the deprecated FormField's DOM structure.
 * Renders: label[htmlFor] -> input[id] association for accessibility.
 */
function FormFieldWrapper({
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
function SelectFieldWrapper({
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

const SOFT_CAP_TYPE_OPTIONS = [
  {value: 'ON_DEMAND', label: 'On Demand'},
  {value: 'TRUE_FORWARD', label: 'True Forward'},
];

/**
 * The modal keeps every field in one state object, so without memo each change
 * to any field re-renders one of these selects per plan category.
 */
const SoftCapTypeField = memo(function SoftCapTypeField({
  capitalizedApiName,
  disabled,
  onChange,
  titleName,
  value,
}: {
  capitalizedApiName: string;
  disabled: boolean;
  onChange: (capitalizedApiName: string, softCapType: string | undefined) => void;
  titleName: string;
  value: string | null | undefined;
}) {
  return (
    <SelectFieldWrapper
      label={`Soft Cap Type ${titleName}`}
      name={`softCapType${capitalizedApiName}`}
    >
      <Select
        name={`softCapType${capitalizedApiName}`}
        id={`id-softCapType${capitalizedApiName}`}
        aria-label={`Soft Cap Type ${titleName}`}
        clearable
        options={SOFT_CAP_TYPE_OPTIONS}
        disabled={disabled}
        value={value ?? null}
        onChange={(option: any) => onChange(capitalizedApiName, option?.value)}
      />
    </SelectFieldWrapper>
  );
});

/**
 * A reserved volume the form sets: a plan category, or a line item of a
 * billing platform plan, whose fields are keyed by its uid.
 */
type PlanItem = {
  capitalizedApiName: string;
  /**
   * A Seer category, or a line item in a shared pool
   */
  hasReservedCpe: boolean;
  titleName: string;
  unitSuffix: string;
  category?: DataCategory;
};

function getPlanItems(plan: Plan): PlanItem[] {
  if (plan.lineItems) {
    const poolMembers = new Set(
      plan.sharedLineItemPools?.flatMap(pool => pool.lineItemUids)
    );
    return plan.lineItems.map(lineItem => ({
      capitalizedApiName: upperFirst(lineItem.uid),
      hasReservedCpe: poolMembers.has(lineItem.uid),
      titleName: lineItem.plural,
      unitSuffix:
        lineItem.units.multiplier === 1 ? '' : ` (in ${lineItem.units.fullName})`,
    }));
  }
  return plan.categories.flatMap(category => {
    const categoryInfo = getCategoryInfoFromPlural(category);
    if (!categoryInfo) {
      return [];
    }
    return [
      {
        capitalizedApiName: upperFirst(categoryInfo.plural),
        category,
        hasReservedCpe: [DataCategory.SEER_AUTOFIX, DataCategory.SEER_SCANNER].includes(
          category
        ),
        titleName: getPlanCategoryName({plan, category, title: true}),
        unitSuffix: isByteCategory(category) ? ' (in GB)' : '',
      },
    ];
  });
}

const LINE_ITEM_FIELD = /^(reservedCpe|reserved|customPrice|softCapType|paygCpe)(.+)$/;

/**
 * Moves a billing platform plan's line item fields out of the form data into
 * the line items the provision endpoint takes.
 */
function popLineItems(postData: Record<string, any>, plan: Plan) {
  const pop = (field: string, uid: string) => {
    const value = postData[`${field}${upperFirst(uid)}`];
    delete postData[`${field}${upperFirst(uid)}`];
    return typeof value === 'number' ? value : undefined;
  };
  const pools = plan.sharedLineItemPools ?? [];
  const poolMembers = new Set(pools.flatMap(pool => pool.lineItemUids));
  return [
    ...(plan.lineItems ?? []).map(({uid}) => {
      const softCapType = postData[`softCapType${upperFirst(uid)}`];
      delete postData[`softCapType${upperFirst(uid)}`];
      const reserved = pop('reserved', uid);
      const customPrice = pop('customPrice', uid);
      return {
        uid,
        ...(poolMembers.has(uid) ? {} : {reserved, customPrice}),
        reservedCpe: pop('reservedCpe', uid),
        paygCpe: pop('paygCpe', uid),
        softCapType:
          softCapType === 'ON_DEMAND' || softCapType === 'TRUE_FORWARD'
            ? softCapType
            : null,
      };
    }),
    ...pools.map(({uid}) => {
      const reserved = pop('reserved', uid);
      return {
        uid,
        // Pools are reserved as a monthly budget in cents.
        reserved: toCents(reserved),
        customPrice: pop('customPrice', uid),
      };
    }),
  ];
}

function getInitialData(
  subscription: Subscription,
  billingConfig: BillingConfig | null
): Pick<ModalState, 'data' | 'provisionablePlans'> {
  const provisionablePlans = billingConfig
    ? billingConfig.planList.reduce<Record<string, Plan>>((acc, plan) => {
        if (
          plan.isEnterprise &&
          // Legacy errors-only enterprise plans (e1, mm2) can no longer be
          // provisioned.
          hasPerformance(plan) &&
          plan.billingInterval === MONTHLY
        ) {
          acc[plan.id] = plan;
        }
        return acc;
      }, {})
    : {};

  const existingPlanId = Object.keys(provisionablePlans).find(
    planId =>
      getIntervalAgnosticPlanId(planId) === getIntervalAgnosticPlanId(subscription.plan)
  );
  const existingPlanIsEnterprise = existingPlanId !== undefined;

  const reservedBudgets = subscription.reservedBudgets;
  const reservedBudgetMetricHistories: Record<string, ReservedBudgetMetricHistory> = {};
  reservedBudgets?.forEach(budget => {
    Object.entries(budget.categories).forEach(([category, info]) => {
      reservedBudgetMetricHistories[category] = info;
    });
  });
  subscription.sharedLineItems?.forEach(pool => {
    Object.assign(reservedBudgetMetricHistories, pool.lineItems);
  });
  const seerBudget = reservedBudgets?.find(
    budget => budget.apiName === ReservedBudgetCategoryType.SEER
  )?.reservedBudget;

  const infoFromMetricHistories: Record<string, any> = {};
  // Billing platform orgs key their fields by line item uid.
  const metricHistories: Array<
    [
      string,
      Pick<BillingMetricHistory, 'customPrice' | 'paygCpe' | 'reserved' | 'softCapType'>,
    ]
  > = subscription.lineItems
    ? subscription.lineItems.map(lineItem => [
        lineItem.uid,
        {
          ...lineItem,
          customPrice: lineItem.customPrice ?? null,
          paygCpe: lineItem.paygCpe ?? null,
          reserved: lineItem.reserved ?? UNLIMITED_RESERVED,
        },
      ])
    : Object.entries(subscription.categories);
  metricHistories.forEach(([category, info]) => {
    const categorySuffix = upperFirst(category);
    infoFromMetricHistories[`reserved${categorySuffix}`] = info.reserved;
    if (existingPlanIsEnterprise) {
      infoFromMetricHistories[`softCapType${categorySuffix}`] = info.softCapType;
      infoFromMetricHistories[`customPrice${categorySuffix}`] = toAnnualDollars(
        info.customPrice,
        subscription.billingInterval
      );
      infoFromMetricHistories[`paygCpe${categorySuffix}`] = toDollars(
        info.paygCpe,
        CPE_DECIMAL_PRECISION
      );
      infoFromMetricHistories[`reservedCpe${categorySuffix}`] = toDollars(
        reservedBudgetMetricHistories[category]?.reservedCpe,
        CPE_DECIMAL_PRECISION
      );
    }
  });
  subscription.sharedLineItems?.forEach(pool => {
    infoFromMetricHistories[`reserved${upperFirst(pool.uid)}`] = toDollars(pool.reserved);
    if (existingPlanIsEnterprise) {
      infoFromMetricHistories[`customPrice${upperFirst(pool.uid)}`] = toAnnualDollars(
        pool.customPrice,
        subscription.billingInterval
      );
    }
  });
  const enterpriseData = existingPlanIsEnterprise
    ? {
        plan: existingPlanId,
        billingInterval: subscription.billingInterval,
        retainOnDemandBudget: false,
        type: subscription.type,
        onDemandInvoicedManual: subscription.onDemandInvoicedManual
          ? subscription.onDemandBudgets?.budgetMode.toString().toUpperCase()
          : subscription.onDemandInvoicedManual === null
            ? null
            : 'DISABLE',
        managed: subscription.isManaged,
        customPricePcss: toAnnualDollars(
          subscription.customPricePcss,
          subscription.billingInterval
        ),
        customPrice: toAnnualDollars(
          subscription.customPrice,
          subscription.billingInterval
        ),
      }
    : {};
  return {
    provisionablePlans,
    data: {
      ...enterpriseData,
      ...infoFromMetricHistories,
      seerBudget: toDollars(seerBudget ?? 0),
    },
  };
}

function ProvisionSubscriptionModal({
  Header,
  Body,
  closeModal,
  billingConfig,
  onSuccess,
  orgId,
  subscription,
}: ModalProps) {
  const [state, setState] = useState<ModalState>(() => ({
    ...getInitialData(subscription, billingConfig),
    effectiveAtDisabled: false,
    errorMessage: null,
  }));

  const endpoint = getApiUrl('/customers/$organizationIdOrSlug/provision-subscription/', {
    path: {organizationIdOrSlug: orgId},
  });

  const isEnablingOnDemandMaxSpend = () =>
    state.data.onDemandInvoicedManual === 'SHARED' ||
    state.data.onDemandInvoicedManual === 'PER_CATEGORY';

  const handleSoftCapTypeChange = useCallback(
    (capitalizedApiName: string, softCapType: string | undefined) => {
      setState(prev => ({
        ...prev,
        data: {
          ...prev.data,
          [`softCapType${capitalizedApiName}`]: softCapType ? softCapType : null,
        },
      }));
    },
    []
  );

  const isEnablingSoftCap = () =>
    Object.entries(state.data)
      .filter(([key, _]) => key.startsWith('softCapType'))
      .some(([_, value]) => value !== null);

  /**
   * If the user has set reserved CPEs for both Seer categories, assume we're setting the Seer budget
   * NOTE: this and probably the way we let users set reserved budgets in this form will need to
   * change if we ever allowed reserved budgets for other subsets of categories
   */
  const isSettingSeerBudget = () =>
    Object.entries(state.data)
      .filter(
        ([key, _]) =>
          key.startsWith('reservedCpeSeerAutofix') ||
          key.startsWith('reservedCpeSeerScanner')
      )
      .every(([_, value]) => value !== null && value !== undefined) &&
    Object.keys(state.data).filter(
      key =>
        key.startsWith('reservedCpeSeerAutofix') ||
        key.startsWith('reservedCpeSeerScanner')
    ).length >= 2;

  const isSettingReservedBudget = (category: DataCategory) => {
    if (
      category === DataCategory.SEER_AUTOFIX ||
      category === DataCategory.SEER_SCANNER
    ) {
      return isSettingSeerBudget();
    }
    return false;
  };

  /**
   * Whether the user has set all the required fields to provision a Seer budget.
   * These include the reserved CPEs and reserved volumes for each Seer category,
   * as well as a budget amount.
   */
  const hasCompleteSeerBudget = () =>
    isSettingSeerBudget() &&
    Object.entries(state.data)
      .filter(([key, _]) => key.startsWith('reservedSeer') && key !== 'reservedSeerUsers')
      .every(([_, value]) => value === RESERVED_BUDGET_QUOTA) &&
    state.data.seerBudget;

  /**
   * If the user is changing the PAYG max spend mode or disabling it,
   * don't retain the customer's existing PAYG max spend settings.
   */
  const disableRetainOnDemand = () => {
    if (state.data.onDemandInvoicedManual === null) {
      // don't show the toggle if there is no ondemand type
      return true;
    }
    const original = subscription.onDemandInvoicedManual
      ? subscription.onDemandBudgets?.budgetMode.toString().toUpperCase()
      : subscription.onDemandInvoicedManual === null
        ? null
        : 'DISABLE';
    return (
      state.data.onDemandInvoicedManual !== original ||
      state.data.onDemandInvoicedManual === 'DISABLE'
    );
  };

  const onSubmitError = (errorData: {responseJSON: Record<string, any>}) => {
    // Display first error message found
    const errors = errorData.responseJSON;
    if (errors) {
      const firstKey = Object.keys(errors)[0];
      if (firstKey) {
        const errorValue = errors[firstKey];
        const message = Array.isArray(errorValue)
          ? errorValue[0]
          : typeof errorValue === 'string'
            ? errorValue
            : JSON.stringify(errorValue);
        setState(prev => ({...prev, errorMessage: message}));
      }
    }
  };

  const handleSubmit = async () => {
    setState(prev => ({...prev, errorMessage: null}));
    const postData: Record<string, any> = {...state.data};

    // Ensure numeric fields are numbers, not strings (Input onChange gives strings)
    for (const key of Object.keys(postData)) {
      const val = postData[key];
      if (typeof val === 'string' && val !== '' && !isNaN(Number(val))) {
        if (
          key.startsWith('reserved') ||
          key.startsWith('customPrice') ||
          key.startsWith('paygCpe') ||
          key.startsWith('reservedCpe') ||
          key === 'seerBudget'
        ) {
          postData[key] = Number(val);
        }
      }
    }

    // Ensure managed reflects the displayed value (plan selected = managed)
    const hasCustomSkuPricesForManaged = Boolean(postData.plan);
    if (hasCustomSkuPricesForManaged) {
      postData.managed = true;
    }

    // clear conflicting fields regarding when the changes take effect
    if (postData.atPeriodEnd || postData.coterm) {
      delete postData.effectiveAt;
    }
    if (!postData.coterm) {
      delete postData.coterm;
    }

    // remove custom price fields if no plan is selected; every provisionable
    // plan is AM Enterprise and has custom SKU prices
    const hasCustomSkuPrices = Boolean(postData.plan);
    if (!hasCustomSkuPrices) {
      const customSkuFields = Object.keys(postData).filter(
        key => key.startsWith('customPrice') && key !== 'customPrice'
      );
      customSkuFields.forEach(key => {
        delete postData[key];
      });
    }

    const allCategories = Object.values(DATA_CATEGORY_INFO).map(c => c.plural);
    const plan = state.provisionablePlans[postData.plan];
    const planCategories = allCategories.filter(c => plan?.categories.includes(c));

    if (plan?.lineItems) {
      // remove fields for any line items that are not in the selected plan
      const planKeys = [...plan.lineItems, ...(plan.sharedLineItemPools ?? [])].map(
        ({uid}) => upperFirst(uid)
      );
      Object.keys(postData).forEach(key => {
        const itemKey = key.match(LINE_ITEM_FIELD)?.[2];
        if (key !== 'customPricePcss' && itemKey && !planKeys.includes(itemKey)) {
          delete postData[key];
        }
      });
    }

    // remove fields for any categories that are not in the selected plan
    allCategories.forEach(category => {
      if (!planCategories.includes(category)) {
        const categorySuffix = upperFirst(category);
        delete postData[`reserved${categorySuffix}`];
        delete postData[`customPrice${categorySuffix}`];
        delete postData[`softCapType${categorySuffix}`];
        delete postData[`paygCpe${categorySuffix}`];
        delete postData[`reservedCpe${categorySuffix}`];
      }
    });

    // remove PAYG fields if the plan is not invoiced
    if (postData.type !== 'invoiced') {
      delete postData.onDemandInvoicedManual;
      const paygCpeFields = Object.keys(postData).filter(key =>
        key.startsWith('paygCpe')
      );
      paygCpeFields.forEach(key => {
        delete postData[key];
      });

      // clear corresponding state
      setState(prev => ({...prev, data: {...prev.data, onDemandInvoicedManual: null}}));
    }

    // soft cap and PAYG max spend are mutually exclusive
    if (isEnablingOnDemandMaxSpend()) {
      Object.keys(postData).forEach(key => {
        if (key.startsWith('softCapType')) {
          postData[key] = null;
          setState(prev => ({...prev, data: {...prev.data, [key]: null}}));
        }
      });
    } else {
      const paygCpeFields = Object.keys(postData).filter(key =>
        key.startsWith('paygCpe')
      );
      paygCpeFields.forEach(key => {
        delete postData[key];
      });
    }
    if (isEnablingSoftCap()) {
      postData.onDemandInvoicedManual = 'DISABLE';
      const paygCpeFields = Object.keys(postData).filter(key =>
        key.startsWith('paygCpe')
      );
      paygCpeFields.forEach(key => {
        delete postData[key];
      });
    }

    // convert any currency fields to the right unit
    Object.entries(postData).forEach(([key, value]) => {
      if (
        (key.startsWith('paygCpe') || key.startsWith('reservedCpe')) &&
        typeof value === 'number'
      ) {
        postData[key] = toCpeCents(value);
      } else if (
        (key.startsWith('customPrice') || key === 'seerBudget') &&
        typeof value === 'number'
      ) {
        postData[key] = toCents(value);
      }
    });

    if (postData.customPrice) {
      // For AM only: If customPrice is set, ensure that it is equal to sum of SKU prices
      const skuSum = Object.entries(postData).reduce((acc, [key, value]) => {
        if (
          key.startsWith('customPrice') &&
          typeof value === 'number' &&
          key !== 'customPrice'
        ) {
          return acc + (value ?? 0);
        }
        return acc;
      }, 0);

      if (hasCustomSkuPrices && postData.customPrice !== skuSum) {
        onSubmitError({
          responseJSON: {
            customPrice: ['Custom Price must be equal to sum of SKU prices'],
          },
        });
        return;
      }
    }

    // override retainOnDemandBudget based on whether user is changing the mode or disabling PAYG, or not
    postData.retainOnDemandBudget = postData.retainOnDemandBudget
      ? !disableRetainOnDemand()
      : false;

    if (postData.plan && !plan?.lineItems) {
      // Setting soft cap types to null if not `ON_DEMAND` or `TRUE_FORWARD` ensures soft cap type
      // is disabled if it was set but is not set with the new provisioning request.
      planCategories.forEach(category => {
        const key = `softCapType${upperFirst(category)}`;
        if (postData[key] !== 'ON_DEMAND' && postData[key] !== 'TRUE_FORWARD') {
          postData[key] = null;
        }
      });

      // Update trueForward object to reflect the new soft cap types
      postData.trueForward = {
        ...planCategories.reduce((acc, category) => {
          return {
            ...acc,
            [category]:
              (postData[`softCapType${upperFirst(category)}`] ?? null) === 'TRUE_FORWARD',
          };
        }, {}),
      };
    }

    postData.reservedBudgets = [];
    if (hasCompleteSeerBudget()) {
      postData.reservedBudgets.push({
        categories: [DataCategory.SEER_AUTOFIX, DataCategory.SEER_SCANNER],
        budget: postData.seerBudget,
      });
    } else {
      delete postData.reservedCpeSeerAutofix;
      delete postData.reservedCpeSeerScanner;
    }
    delete postData.seerBudget;

    if (plan?.lineItems) {
      postData.lineItems = popLineItems(postData, plan);
      delete postData.reservedBudgets;
    }

    try {
      await fetchMutation({method: 'POST', url: endpoint, data: postData});
      onSuccess();
      closeModal();
    } catch (error: any) {
      onSubmitError({responseJSON: error.responseJSON});
    }
  };

  const {data} = state;

  // every provisionable plan is AM Enterprise and has custom SKU prices
  const hasCustomSkuPrices = Boolean(data.plan);
  const hasCustomPrice = hasCustomSkuPrices || !!data.managed; // Refers to ACV
  const selectedPlan = state.provisionablePlans[data.plan];
  const planItems = selectedPlan ? getPlanItems(selectedPlan) : [];
  const pools = selectedPlan?.sharedLineItemPools ?? [];

  return (
    <Fragment>
      <Header>
        <Heading as="h4">Provision Subscription Changes</Heading>
      </Header>
      <Body>
        <form
          onSubmit={e => {
            e.preventDefault();
            handleSubmit();
          }}
        >
          {state.errorMessage ? (
            <div className="alert alert-error">{state.errorMessage}</div>
          ) : null}
          <Grid gap="2xl" columns="1fr 1fr">
            <div>
              <SelectFieldWrapper label="Plan" name="plan">
                <Select
                  name="plan"
                  id="id-plan"
                  aria-label="Plan"
                  clearable={false}
                  options={Object.entries(state.provisionablePlans)
                    .reverse()
                    .map(([id, plan]) => ({
                      value: id,
                      label: `${plan.name} (${plan.id})`,
                    }))}
                  onChange={(option: any) => {
                    const v = option?.value;
                    // Reset reserved CPEs when changing plans
                    const nextReservedCpes = Object.keys(state.data)
                      .filter(key => key.startsWith('reservedCpe'))
                      .reduce<Record<string, null>>((acc, key) => {
                        return {...acc, [key]: null};
                      }, {});
                    setState(prev => ({
                      ...prev,
                      data: {...prev.data, plan: v, ...nextReservedCpes},
                    }));
                  }}
                  value={state.data.plan}
                />
              </SelectFieldWrapper>
              <FormFieldWrapper
                label={`Apply Changes at the End of the Current Billing Period (${prettyDate(
                  subscription.billingPeriodEnd
                )})`}
                name="atPeriodEnd"
              >
                <Switch
                  id="id-atPeriodEnd"
                  disabled={state.data.coterm}
                  checked={!!state.data.atPeriodEnd}
                  onChange={(e: React.ChangeEvent<HTMLInputElement>) => {
                    const v = e.target.checked;
                    setState(prev => ({
                      ...prev,
                      effectiveAtDisabled: !!v,
                      data: {...prev.data, atPeriodEnd: v},
                    }));
                  }}
                />
              </FormFieldWrapper>
              <FormFieldWrapper
                label="Apply Changes To Current Subscription"
                name="coterm"
              >
                <Switch
                  id="id-coterm"
                  disabled={state.data.atPeriodEnd}
                  checked={!!state.data.coterm}
                  onChange={(e: React.ChangeEvent<HTMLInputElement>) => {
                    const v = e.target.checked;
                    setState(prev => ({
                      ...prev,
                      data: {...prev.data, coterm: v},
                      effectiveAtDisabled: !!v,
                    }));
                  }}
                />
              </FormFieldWrapper>
              <FormFieldWrapper
                label="Start Date"
                name="effectiveAt"
                help="The date at which this change should take effect."
              >
                <Input
                  id="id-effectiveAt"
                  type="date"
                  name="effectiveAt"
                  disabled={state.effectiveAtDisabled}
                  required={!state.effectiveAtDisabled}
                  value={state.data.effectiveAt ?? ''}
                  onChange={(e: React.ChangeEvent<HTMLInputElement>) =>
                    setState(prev => ({
                      ...prev,
                      data: {...prev.data, effectiveAt: e.target.value},
                    }))
                  }
                />
              </FormFieldWrapper>
              <SelectFieldWrapper label="Billing Interval" name="billingInterval">
                <Select
                  name="billingInterval"
                  id="id-billingInterval"
                  aria-label="Billing Interval"
                  options={[
                    {value: 'annual', label: 'Annual'},
                    {value: 'monthly', label: 'Monthly'},
                  ]}
                  disabled={!state.data.plan}
                  value={state.data.billingInterval}
                  onChange={(option: any) => {
                    const v = option?.value;
                    setState(prev => ({
                      ...prev,
                      data: {...state.data, billingInterval: v},
                    }));
                  }}
                />
              </SelectFieldWrapper>
              <FormFieldWrapper label="Managed Subscription" name="managed">
                <Switch
                  id="id-managed"
                  checked={!!(hasCustomSkuPrices || state.data.managed)}
                  onChange={(e: React.ChangeEvent<HTMLInputElement>) => {
                    const v = e.target.checked;
                    setState(prev => ({
                      ...prev,
                      data: {
                        ...prev.data,
                        managed: v,
                        customPrice: v ? prev.data.customPrice : '',
                      },
                    }));
                  }}
                />
              </FormFieldWrapper>

              <SelectFieldWrapper label="Billing Type" name="type">
                <Select
                  name="type"
                  id="id-type"
                  aria-label="Billing Type"
                  options={[
                    {value: 'invoiced', label: 'Invoiced'},
                    {value: 'credit_card', label: 'Credit Card'},
                  ]}
                  onChange={(option: any) => {
                    const v = option?.value;
                    if (v === 'credit_card') {
                      setState(prev => ({
                        ...prev,
                        data: {...prev.data, onDemandInvoicedManual: ''},
                      }));
                    }
                    setState(prev => ({...prev, data: {...prev.data, type: v}}));
                  }}
                  value={state.data.type}
                />
              </SelectFieldWrapper>
              {state.data.type === 'invoiced' && (
                <SelectFieldWrapper
                  label={`${selectedPlan ? displayBudgetName(selectedPlan, {title: true}) : 'Pay-as-you-go'} Max Spend Setting`}
                  name="onDemandInvoicedManual"
                  help={`Used to enable (Shared or Per Category) or disable ${selectedPlan ? displayBudgetName(selectedPlan) : 'pay-as-you-go'} max spend for invoiced customers. Cannot be provisioned with soft cap.`}
                >
                  <Select
                    name="onDemandInvoicedManual"
                    id="id-onDemandInvoicedManual"
                    aria-label={`${selectedPlan ? displayBudgetName(selectedPlan, {title: true}) : 'Pay-as-you-go'} Max Spend Setting`}
                    options={
                      // per-category max spend is only available on plans
                      // with on-demand budget modes
                      selectedPlan && !selectedPlan.hasOnDemandModes
                        ? [
                            {value: 'SHARED', label: 'Shared'},
                            {value: 'DISABLE', label: 'Disable'},
                          ]
                        : [
                            {value: 'SHARED', label: 'Shared'},
                            {value: 'PER_CATEGORY', label: 'Per Category'},
                            {value: 'DISABLE', label: 'Disable'},
                          ]
                    }
                    clearable
                    disabled={state.data.type === 'credit_card' || isEnablingSoftCap()}
                    value={state.data.onDemandInvoicedManual}
                    onChange={(option: any) => {
                      const v = option?.value;
                      setState(prev => ({
                        ...prev,
                        data: {...prev.data, onDemandInvoicedManual: v ? v : null},
                      }));
                    }}
                  />
                </SelectFieldWrapper>
              )}

              {!disableRetainOnDemand() && (
                <FormFieldWrapper
                  label={`Retain ${selectedPlan ? displayBudgetName(selectedPlan, {title: true}) : 'Pay-as-you-go'} Budget`}
                  name="retainOnDemandBudget"
                  help={`Check to retain the customer's current ${selectedPlan ? displayBudgetName(selectedPlan, {title: true}) : 'Pay-as-you-go'} Budget. Otherwise, the customer's ${selectedPlan ? displayBudgetName(selectedPlan) : 'Pay-as-you-go'} Budget will be set based on the default calculations (0.5 times the monthly plan price).`}
                >
                  <Switch
                    id="id-retainOnDemandBudget"
                    checked={!!state.data.retainOnDemandBudget}
                    onChange={(e: React.ChangeEvent<HTMLInputElement>) => {
                      const v = e.target.checked;
                      setState(prev => ({
                        ...prev,
                        data: {...prev.data, retainOnDemandBudget: v},
                      }));
                    }}
                  />
                </FormFieldWrapper>
              )}
              {planItems.length > 0 && (
                <Fragment>
                  <SectionHeader>Plan Quotas</SectionHeader>
                  <SectionHeaderDescription>
                    Monthly quantities for each SKU
                  </SectionHeaderDescription>
                  {planItems.map(item => {
                    const {capitalizedApiName, titleName} = item;
                    const suffix = item.unitSuffix;
                    return (
                      <Fragment key={capitalizedApiName}>
                        <FormFieldWrapper
                          label={`Reserved ${titleName}${suffix}`}
                          name={`reserved${capitalizedApiName}`}
                        >
                          <Input
                            id={`id-reserved${capitalizedApiName}`}
                            type="number"
                            name={`reserved${capitalizedApiName}`}
                            required
                            disabled={
                              Number(state.data[`reservedCpe${capitalizedApiName}`]) > 0
                            }
                            value={state.data[`reserved${capitalizedApiName}`] ?? ''}
                            onChange={(e: React.ChangeEvent<HTMLInputElement>) =>
                              setState(prev => ({
                                ...prev,
                                data: {
                                  ...prev.data,
                                  [`reserved${capitalizedApiName}`]: e.target.value
                                    ? Number(e.target.value)
                                    : '',
                                },
                              }))
                            }
                          />
                        </FormFieldWrapper>
                        <SoftCapTypeField
                          capitalizedApiName={capitalizedApiName}
                          titleName={titleName}
                          disabled={isEnablingOnDemandMaxSpend()}
                          value={state.data[`softCapType${capitalizedApiName}`]}
                          onChange={handleSoftCapTypeChange}
                        />
                        {item.hasReservedCpe && (
                          <FormFieldWrapper
                            label={`Reserved Cost-Per-Event ${titleName}`}
                            name={`reservedCpe${capitalizedApiName}`}
                          >
                            <DollarsAndCentsContainer>
                              <span className="dollar-sign">$</span>
                              <Input
                                id={`id-reservedCpe${capitalizedApiName}`}
                                type="number"
                                name={`reservedCpe${capitalizedApiName}`}
                                step={0.00000001}
                                min={0}
                                max={1}
                                value={data[`reservedCpe${capitalizedApiName}`] ?? ''}
                                onChange={(e: React.ChangeEvent<HTMLInputElement>) => {
                                  const v = e.target.value;
                                  // Normalize and validate CPE value before updating state
                                  const normalizedValue =
                                    typeof v === 'number'
                                      ? v
                                      : parseFloat(String(v || '').trim());

                                  setState(prev => {
                                    const updates: Record<string, any> = {
                                      [`reservedCpe${capitalizedApiName}`]: v,
                                    };

                                    if (
                                      Number.isFinite(normalizedValue) &&
                                      normalizedValue > 0
                                    ) {
                                      // Set reserved to RESERVED_BUDGET_QUOTA when CPE has a valid positive value
                                      // This indicates the category should use budget-based billing
                                      updates[`reserved${capitalizedApiName}`] =
                                        RESERVED_BUDGET_QUOTA;
                                    } else if (
                                      prev.data[`reserved${capitalizedApiName}`] ===
                                      RESERVED_BUDGET_QUOTA
                                    ) {
                                      // Clear reserved field when CPE is invalid to maintain consistency
                                      // and allow manual reserved quantity input
                                      updates[`reserved${capitalizedApiName}`] = '';
                                    }
                                    // Otherwise, leave reserved unchanged

                                    return {...prev, data: {...prev.data, ...updates}};
                                  });
                                }}
                                onBlur={() => {
                                  const currentValue = parseFloat(
                                    state.data[`reservedCpe${capitalizedApiName}`]
                                  );
                                  if (!isNaN(currentValue)) {
                                    setState(prev => ({
                                      ...prev,
                                      data: {
                                        ...prev.data,
                                        [`reservedCpe${capitalizedApiName}`]:
                                          currentValue.toFixed(CPE_DECIMAL_PRECISION),
                                      },
                                    }));
                                  }
                                }}
                              />
                            </DollarsAndCentsContainer>
                          </FormFieldWrapper>
                        )}
                        {isEnablingOnDemandMaxSpend() && (
                          <FormFieldWrapper
                            label={`${selectedPlan ? displayBudgetName(selectedPlan, {title: true}) : 'Pay-as-you-go'} Cost-Per-Event ${titleName}`}
                            name={`paygCpe${capitalizedApiName}`}
                          >
                            <DollarsAndCentsContainer>
                              <span className="dollar-sign">$</span>
                              <Input
                                id={`id-paygCpe${capitalizedApiName}`}
                                type="number"
                                name={`paygCpe${capitalizedApiName}`}
                                step={0.00000001}
                                min={0.00000001}
                                max={1}
                                required
                                value={data[`paygCpe${capitalizedApiName}`] ?? ''}
                                onChange={(e: React.ChangeEvent<HTMLInputElement>) =>
                                  setState(prev => ({
                                    ...prev,
                                    data: {
                                      ...prev.data,
                                      [`paygCpe${capitalizedApiName}`]: e.target.value,
                                    },
                                  }))
                                }
                                onBlur={() => {
                                  const currentValue = parseFloat(
                                    state.data[`paygCpe${capitalizedApiName}`]
                                  );
                                  if (!isNaN(currentValue)) {
                                    setState(prev => ({
                                      ...prev,
                                      data: {
                                        ...prev.data,
                                        [`paygCpe${capitalizedApiName}`]:
                                          currentValue.toFixed(CPE_DECIMAL_PRECISION),
                                      },
                                    }));
                                  }
                                }}
                              />
                            </DollarsAndCentsContainer>
                          </FormFieldWrapper>
                        )}
                      </Fragment>
                    );
                  })}
                  {pools.map(pool => (
                    <FormFieldWrapper
                      key={pool.uid}
                      label={`Reserved Budget for ${pool.plural}`}
                      name={`reserved${upperFirst(pool.uid)}`}
                      help={`Monthly reserved budget for ${pool.plural}`}
                    >
                      <DollarsContainer>
                        <span className="dollar-sign">$</span>
                        <Input
                          id={`id-reserved${upperFirst(pool.uid)}`}
                          type="number"
                          name={`reserved${upperFirst(pool.uid)}`}
                          value={data[`reserved${upperFirst(pool.uid)}`] ?? ''}
                          onChange={(e: React.ChangeEvent<HTMLInputElement>) =>
                            setState(prev => ({
                              ...prev,
                              data: {
                                ...prev.data,
                                [`reserved${upperFirst(pool.uid)}`]: e.target.value
                                  ? Number(e.target.value)
                                  : '',
                              },
                            }))
                          }
                        />
                      </DollarsContainer>
                    </FormFieldWrapper>
                  ))}
                  {isSettingSeerBudget() && (
                    <FormFieldWrapper
                      label="Seer Budget"
                      name="seerBudget"
                      help="Monthly reserved budget for Seer"
                    >
                      <DollarsContainer>
                        <span className="dollar-sign">$</span>
                        <Input
                          id="id-seerBudget"
                          type="number"
                          name="seerBudget"
                          required={isSettingSeerBudget()}
                          value={data.seerBudget ?? ''}
                          onChange={(e: React.ChangeEvent<HTMLInputElement>) =>
                            setState(prev => ({
                              ...prev,
                              data: {
                                ...prev.data,
                                seerBudget: e.target.value ? Number(e.target.value) : '',
                              },
                            }))
                          }
                        />
                      </DollarsContainer>
                    </FormFieldWrapper>
                  )}
                </Fragment>
              )}
            </div>
            <div>
              <SectionHeader>Reserved Volume Prices</SectionHeader>
              <SectionHeaderDescription>
                Annual prices for reserved volumes, in whole dollars.
              </SectionHeaderDescription>
              {[
                // Line items in a shared pool are priced through their pool.
                ...planItems.filter(item => item.category || !item.hasReservedCpe),
                ...pools.map(pool => ({
                  capitalizedApiName: upperFirst(pool.uid),
                  category: undefined,
                  titleName: pool.plural,
                })),
              ].map(({capitalizedApiName, category, titleName}) => {
                const settingReservedBudget =
                  category !== undefined && isSettingReservedBudget(category);
                const isDisabled =
                  settingReservedBudget && category === DataCategory.SEER_SCANNER;
                const priceSuffix =
                  settingReservedBudget && category === DataCategory.SEER_AUTOFIX
                    ? ` (${toTitleCase(
                        Object.values(
                          selectedPlan?.availableReservedBudgetTypes ?? {}
                        ).find(budgetInfo => budgetInfo.dataCategories.includes(category))
                          ?.productName ?? ''
                      )} ARR)`
                    : '';
                return (
                  <FormFieldWrapper
                    key={`customPrice${capitalizedApiName}`}
                    label={`Price for ${titleName}${priceSuffix}`}
                    name={`customPrice${capitalizedApiName}`}
                  >
                    <DollarsContainer>
                      <span className="dollar-sign">$</span>
                      <Input
                        id={`id-customPrice${capitalizedApiName}`}
                        type="number"
                        name={`customPrice${capitalizedApiName}`}
                        disabled={!hasCustomSkuPrices || isDisabled}
                        required={hasCustomSkuPrices}
                        value={
                          isDisabled
                            ? 0
                            : (data[`customPrice${capitalizedApiName}`] ?? '')
                        }
                        onChange={(e: React.ChangeEvent<HTMLInputElement>) =>
                          setState(prev => ({
                            ...prev,
                            data: {
                              ...prev.data,
                              [`customPrice${capitalizedApiName}`]: e.target.value
                                ? Number(e.target.value)
                                : '',
                            },
                          }))
                        }
                      />
                    </DollarsContainer>
                  </FormFieldWrapper>
                );
              })}
              <FormFieldWrapper label="Price for PCSS" name="customPricePcss">
                <DollarsContainer>
                  <span className="dollar-sign">$</span>
                  <Input
                    id="id-customPricePcss"
                    type="number"
                    name="customPricePcss"
                    disabled={!hasCustomSkuPrices}
                    required={hasCustomSkuPrices}
                    value={data.customPricePcss ?? ''}
                    onChange={(e: React.ChangeEvent<HTMLInputElement>) =>
                      setState(prev => ({
                        ...prev,
                        data: {
                          ...prev.data,
                          customPricePcss: e.target.value ? Number(e.target.value) : '',
                        },
                      }))
                    }
                  />
                </DollarsContainer>
              </FormFieldWrapper>

              <FormFieldWrapper
                label="Annual Contract Value"
                name="customPrice"
                help="Used as a checksum, must be equal to sum of prices above"
              >
                <DollarsContainer>
                  <span className="dollar-sign">$</span>
                  <Input
                    id="id-customPrice"
                    type="number"
                    name="customPrice"
                    required={hasCustomPrice}
                    disabled={!hasCustomPrice}
                    value={data.customPrice ?? ''}
                    onChange={(e: React.ChangeEvent<HTMLInputElement>) =>
                      setState(prev => ({
                        ...prev,
                        data: {
                          ...prev.data,
                          customPrice: e.target.value ? Number(e.target.value) : '',
                        },
                      }))
                    }
                  />
                </DollarsContainer>
              </FormFieldWrapper>
            </div>
          </Grid>
          <div className="modal-footer">
            <button type="button" className="btn btn-default" onClick={closeModal}>
              Cancel
            </button>
            <button type="submit" className="btn btn-primary">
              Submit
            </button>
          </div>
        </form>
      </Body>
    </Fragment>
  );
}

const SectionHeader = styled('h5')`
  margin-bottom: 0;
`;

const SectionHeaderDescription = styled('small')`
  display: block;
  margin-bottom: ${p => p.theme.space['2xl']};
`;

const modalCss = css`
  width: 100%;
  max-width: 1200px;
`;

const DollarsContainer = styled('div')`
  display: flex;

  span[class='dollar-sign'] {
    padding: ${p => p.theme.space.lg};
  }
`;

const DollarsAndCentsContainer = styled('div')`
  display: flex;

  span[class='dollar-sign'] {
    padding: ${p => p.theme.space.lg};
  }
`;

type Options = Pick<Props, 'orgId' | 'subscription' | 'onSuccess' | 'billingConfig'>;

export const triggerProvisionSubscription = (opts: Options) =>
  openModal(deps => <ProvisionSubscriptionModal {...deps} {...opts} />, {modalCss});
