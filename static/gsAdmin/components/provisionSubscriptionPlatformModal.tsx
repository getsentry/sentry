import {Fragment, useState} from 'react';

import {Button} from '@sentry/scraps/button';
import {Input} from '@sentry/scraps/input';
import {Flex, Grid, Stack} from '@sentry/scraps/layout';
import type {ModalRenderProps} from '@sentry/scraps/modal';
import {Select} from '@sentry/scraps/select';
import {Switch} from '@sentry/scraps/switch';
import {Heading, Text} from '@sentry/scraps/text';

import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';

import {
  CPE_DECIMAL_PRECISION,
  findExistingPlanId,
  FormFieldWrapper,
  fromCpeCents,
  getOnDemandInvoicedManual,
  getProvisionablePlans,
  SelectFieldWrapper,
  SOFT_CAP_TYPE_OPTIONS,
  toAnnualDollars,
  toCents,
  toCpeCents,
  toDollars,
} from 'admin/components/provisionSubscriptionUtils';
import {prettyDate} from 'admin/utils';
import type {BillingConfig, Plan, Subscription} from 'getsentry/types';
import {displayBudgetName} from 'getsentry/utils/billing';

type Props = ModalRenderProps & {
  billingConfig: BillingConfig | null;
  onSuccess: () => void;
  orgId: string;
  subscription: Subscription;
};

type LineItemFields = {
  /**
   * Annual whole dollars
   */
  customPrice: number | '';
  /**
   * Dollars
   */
  paygCpe: string;
  /**
   * Display units, or dollars for pools
   */
  reserved: number | '';
  /**
   * Dollars
   */
  reservedCpe: string;
  softCapType: string | null;
};

type DealFields = {
  atPeriodEnd: boolean;
  billingInterval: string | undefined;
  coterm: boolean;
  customPrice: number | '';
  customPricePcss: number | '';
  effectiveAt: string;
  managed: boolean;
  onDemandInvoicedManual: string | null | undefined;
  plan: string | undefined;
  type: string | undefined;
};

type LineItemPayload = {
  uid: string;
  customPrice?: number;
  paygCpe?: number;
  reserved?: number;
  reservedCpe?: number;
  softCapType?: string | null;
};

const PAYG_MAX_SPEND_MODES = ['SHARED', 'PER_CATEGORY'];

function formatCpe(cpeCents: number | null | undefined) {
  const dollars = fromCpeCents(cpeCents);
  return typeof dollars === 'number' ? dollars.toFixed(CPE_DECIMAL_PRECISION) : '';
}

function numberOrEmpty(value: number | null | undefined): number | '' {
  return typeof value === 'number' ? value : '';
}

/**
 * The form's fields for each of the plan's line items and shared pools, filled
 * in from the subscription's contract where it has the same line item.
 */
function getLineItemFields(
  plan: Plan | undefined,
  subscription: Subscription
): Record<string, LineItemFields> {
  const current = new Map(
    (subscription.lineItems ?? []).map(lineItem => [lineItem.uid, lineItem])
  );
  const sharedLineItems = subscription.sharedLineItems ?? [];
  const currentPools = new Map(sharedLineItems.map(pool => [pool.uid, pool]));
  const reservedCpes = new Map(
    sharedLineItems.flatMap(pool =>
      Object.entries(pool.lineItems).map(([uid, member]) => [uid, member.reservedCpe])
    )
  );
  const annualDollars = (cents: number | null | undefined) =>
    numberOrEmpty(toAnnualDollars(cents, subscription.billingInterval));
  return Object.fromEntries([
    ...(plan?.lineItems ?? []).map(({uid}) => {
      const lineItem = current.get(uid);
      const reservedCpe = toDollars(reservedCpes.get(uid), CPE_DECIMAL_PRECISION);
      return [
        uid,
        {
          // Pool members report RESERVED_BUDGET_QUOTA; their pool is reserved instead.
          reserved: reservedCpes.has(uid) ? '' : numberOrEmpty(lineItem?.reserved),
          customPrice: annualDollars(lineItem?.customPrice),
          paygCpe: formatCpe(lineItem?.paygCpe),
          reservedCpe:
            typeof reservedCpe === 'number'
              ? reservedCpe.toFixed(CPE_DECIMAL_PRECISION)
              : '',
          softCapType: lineItem?.softCapType ?? null,
        },
      ];
    }),
    ...(plan?.sharedLineItemPools ?? []).map(({uid}) => {
      const pool = currentPools.get(uid);
      return [
        uid,
        {
          // Pools are reserved as a budget in cents.
          reserved: numberOrEmpty(toDollars(pool?.reserved)),
          customPrice: annualDollars(pool?.customPrice),
          paygCpe: '',
          reservedCpe: '',
          softCapType: null,
        },
      ];
    }),
  ]);
}

function getInitialDeal(
  subscription: Subscription,
  existingPlanId: string | undefined
): DealFields {
  const deal: DealFields = {
    atPeriodEnd: false,
    billingInterval: undefined,
    coterm: false,
    customPrice: '',
    customPricePcss: '',
    effectiveAt: '',
    managed: false,
    onDemandInvoicedManual: undefined,
    plan: undefined,
    type: undefined,
  };
  if (existingPlanId === undefined) {
    return deal;
  }
  return {
    ...deal,
    plan: existingPlanId,
    billingInterval: subscription.billingInterval,
    type: subscription.type,
    onDemandInvoicedManual: getOnDemandInvoicedManual(subscription),
    managed: subscription.isManaged,
    customPricePcss: numberOrEmpty(
      toAnnualDollars(subscription.customPricePcss, subscription.billingInterval)
    ),
    customPrice: numberOrEmpty(
      toAnnualDollars(subscription.customPrice, subscription.billingInterval)
    ),
  };
}

function parseNumber(value: string): number | '' {
  return value ? Number(value) : '';
}

function getErrorMessage(responseJSON: Record<string, unknown> | undefined) {
  const firstValue = responseJSON ? Object.values(responseJSON)[0] : undefined;
  if (firstValue === undefined) {
    return null;
  }
  if (Array.isArray(firstValue)) {
    return String(firstValue[0]);
  }
  return typeof firstValue === 'string' ? firstValue : JSON.stringify(firstValue);
}

/**
 * Provisions an enterprise deal for an organization on the billing platform,
 * with a field per line item of the selected package.
 */
export function ProvisionSubscriptionPlatformModal({
  Header,
  Body,
  closeModal,
  billingConfig,
  onSuccess,
  orgId,
  subscription,
}: Props) {
  const [provisionablePlans] = useState(() => getProvisionablePlans(billingConfig));
  const [deal, setDeal] = useState<DealFields>(() =>
    getInitialDeal(subscription, findExistingPlanId(provisionablePlans, subscription))
  );
  const [lineItemFields, setLineItemFields] = useState(() =>
    getLineItemFields(deal.plan ? provisionablePlans[deal.plan] : undefined, subscription)
  );
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const selectedPlan = deal.plan ? provisionablePlans[deal.plan] : undefined;
  const lineItems = selectedPlan?.lineItems ?? [];
  const pools = selectedPlan?.sharedLineItemPools ?? [];
  const poolUidByLineItemUid = new Map(
    pools.flatMap(pool => pool.lineItemUids.map(uid => [uid, pool.uid] as const))
  );
  const budgetName = selectedPlan
    ? displayBudgetName(selectedPlan, {title: true})
    : 'Pay-as-you-go';
  const isInvoiced = deal.type === 'invoiced';
  const isEnablingMaxSpend =
    isInvoiced && PAYG_MAX_SPEND_MODES.includes(deal.onDemandInvoicedManual ?? '');
  const isEnablingSoftCap = lineItems.some(lineItem =>
    Boolean(lineItemFields[lineItem.uid]?.softCapType)
  );
  const effectiveAtDisabled = deal.atPeriodEnd || deal.coterm;
  // A selected plan is always an enterprise plan, which is always managed.
  const isManaged = Boolean(deal.plan) || deal.managed;

  const updateDeal = (changes: Partial<DealFields>) =>
    setDeal(prev => ({...prev, ...changes}));

  const updateLineItem = (uid: string, changes: Partial<LineItemFields>) =>
    setLineItemFields(prev => ({...prev, [uid]: {...prev[uid]!, ...changes}}));

  const formatCpeOnBlur = (uid: string, field: 'paygCpe' | 'reservedCpe') => {
    const value = parseFloat(lineItemFields[uid]?.[field] ?? '');
    if (!isNaN(value)) {
      updateLineItem(uid, {[field]: value.toFixed(CPE_DECIMAL_PRECISION)});
    }
  };

  const poolReserved = (poolUid: string) => {
    const reserved = lineItemFields[poolUid]?.reserved;
    return typeof reserved === 'number' && reserved > 0;
  };

  const getLineItemsPayload = (): LineItemPayload[] => [
    ...lineItems.map(lineItem => {
      const fields = lineItemFields[lineItem.uid]!;
      const payload: LineItemPayload = {
        uid: lineItem.uid,
        softCapType: isEnablingMaxSpend ? null : fields.softCapType,
      };
      const poolUid = poolUidByLineItemUid.get(lineItem.uid);
      if (poolUid === undefined) {
        if (fields.reserved !== '') {
          payload.reserved = fields.reserved;
        }
        if (fields.customPrice !== '') {
          payload.customPrice = toCents(fields.customPrice);
        }
      } else if (poolReserved(poolUid) && fields.reservedCpe !== '') {
        // A member's reserved CPE only applies with its pool's budget.
        payload.reservedCpe = toCpeCents(Number(fields.reservedCpe));
      }
      if (isEnablingMaxSpend && fields.paygCpe !== '') {
        payload.paygCpe = toCpeCents(Number(fields.paygCpe));
      }
      return payload;
    }),
    ...pools.map(pool => {
      const fields = lineItemFields[pool.uid]!;
      const payload: LineItemPayload = {uid: pool.uid};
      if (fields.reserved !== '') {
        payload.reserved = toCents(fields.reserved);
      }
      if (fields.customPrice !== '') {
        payload.customPrice = toCents(fields.customPrice);
      }
      return payload;
    }),
  ];

  const handleSubmit = async () => {
    setErrorMessage(null);
    if (!deal.plan) {
      setErrorMessage('Select a plan.');
      return;
    }
    const lineItemsPayload = getLineItemsPayload();
    const customPricePcss =
      deal.customPricePcss === '' ? undefined : toCents(deal.customPricePcss);
    const customPrice = deal.customPrice === '' ? undefined : toCents(deal.customPrice);

    if (customPrice) {
      const skuSum = lineItemsPayload.reduce(
        (acc, lineItem) => acc + (lineItem.customPrice ?? 0),
        customPricePcss ?? 0
      );
      if (customPrice !== skuSum) {
        setErrorMessage('Custom Price must be equal to sum of SKU prices');
        return;
      }
    }

    const data: Record<string, unknown> = {
      plan: deal.plan,
      billingInterval: deal.billingInterval,
      managed: isManaged,
      type: deal.type,
      customPrice,
      customPricePcss,
      lineItems: lineItemsPayload,
    };
    if (deal.atPeriodEnd) {
      data.atPeriodEnd = true;
    } else if (deal.coterm) {
      data.coterm = true;
    } else {
      data.effectiveAt = deal.effectiveAt;
    }
    if (isInvoiced) {
      // Soft caps and a PAYG max spend are mutually exclusive.
      data.onDemandInvoicedManual = isEnablingSoftCap
        ? 'DISABLE'
        : (deal.onDemandInvoicedManual ?? null);
    }

    try {
      await fetchMutation({
        method: 'POST',
        url: getApiUrl('/customers/$organizationIdOrSlug/provision-subscription/', {
          path: {organizationIdOrSlug: orgId},
        }),
        data,
      });
      onSuccess();
      closeModal();
    } catch (error: any) {
      setErrorMessage(getErrorMessage(error.responseJSON));
    }
  };

  return (
    <Fragment>
      <Header>Provision Subscription Changes</Header>
      <Body>
        <form
          onSubmit={e => {
            e.preventDefault();
            handleSubmit();
          }}
        >
          {errorMessage ? <div className="alert alert-error">{errorMessage}</div> : null}
          <Grid gap="2xl" columns="1fr 1fr">
            <div>
              <SelectFieldWrapper label="Plan" name="plan">
                <Select
                  name="plan"
                  id="id-plan"
                  aria-label="Plan"
                  clearable={false}
                  options={Object.entries(provisionablePlans)
                    .reverse()
                    .map(([id, plan]) => ({
                      value: id,
                      label: `${plan.name} (${plan.id})`,
                    }))}
                  value={deal.plan ?? null}
                  onChange={(option: {value: string} | null) => {
                    const plan = option?.value;
                    updateDeal({plan});
                    setLineItemFields(
                      getLineItemFields(
                        plan ? provisionablePlans[plan] : undefined,
                        subscription
                      )
                    );
                  }}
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
                  disabled={deal.coterm}
                  checked={deal.atPeriodEnd}
                  onChange={(e: React.ChangeEvent<HTMLInputElement>) =>
                    updateDeal({atPeriodEnd: e.target.checked})
                  }
                />
              </FormFieldWrapper>
              <FormFieldWrapper
                label="Apply Changes To Current Subscription"
                name="coterm"
              >
                <Switch
                  id="id-coterm"
                  disabled={deal.atPeriodEnd}
                  checked={deal.coterm}
                  onChange={(e: React.ChangeEvent<HTMLInputElement>) =>
                    updateDeal({coterm: e.target.checked})
                  }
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
                  disabled={effectiveAtDisabled}
                  required={!effectiveAtDisabled}
                  value={deal.effectiveAt}
                  onChange={(e: React.ChangeEvent<HTMLInputElement>) =>
                    updateDeal({effectiveAt: e.target.value})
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
                  disabled={!deal.plan}
                  value={deal.billingInterval ?? null}
                  onChange={(option: {value: string} | null) =>
                    updateDeal({billingInterval: option?.value})
                  }
                />
              </SelectFieldWrapper>
              <FormFieldWrapper label="Managed Subscription" name="managed">
                <Switch
                  id="id-managed"
                  checked={isManaged}
                  onChange={(e: React.ChangeEvent<HTMLInputElement>) =>
                    updateDeal({
                      managed: e.target.checked,
                      customPrice: e.target.checked ? deal.customPrice : '',
                    })
                  }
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
                  value={deal.type ?? null}
                  onChange={(option: {value: string} | null) =>
                    updateDeal({type: option?.value})
                  }
                />
              </SelectFieldWrapper>
              {isInvoiced && (
                <SelectFieldWrapper
                  label={`${budgetName} Max Spend Setting`}
                  name="onDemandInvoicedManual"
                  help={`Used to enable (Shared or Per Category) or disable ${budgetName.toLowerCase()} max spend for invoiced customers. Cannot be provisioned with soft cap.`}
                >
                  <Select
                    name="onDemandInvoicedManual"
                    id="id-onDemandInvoicedManual"
                    aria-label={`${budgetName} Max Spend Setting`}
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
                    disabled={isEnablingSoftCap}
                    value={deal.onDemandInvoicedManual ?? null}
                    onChange={(option: {value: string} | null) =>
                      updateDeal({onDemandInvoicedManual: option?.value ?? null})
                    }
                  />
                </SelectFieldWrapper>
              )}
              {lineItems.length + pools.length > 0 && (
                <Fragment>
                  <SectionHeader
                    title="Plan Quotas"
                    description="Monthly quantities for each SKU"
                  />
                  {lineItems.map(lineItem => {
                    const fields = lineItemFields[lineItem.uid]!;
                    const {uid, plural} = lineItem;
                    const poolUid = poolUidByLineItemUid.get(uid);
                    return (
                      <Fragment key={uid}>
                        {poolUid === undefined && (
                          <FormFieldWrapper
                            label={`Reserved ${plural}${lineItem.units.multiplier === 1 ? '' : ` (in ${lineItem.units.fullName})`}`}
                            name={`reserved-${uid}`}
                            help="Leave blank for the package's reserved volume."
                          >
                            <Input
                              id={`id-reserved-${uid}`}
                              type="number"
                              value={fields.reserved}
                              onChange={(e: React.ChangeEvent<HTMLInputElement>) =>
                                updateLineItem(uid, {
                                  reserved: parseNumber(e.target.value),
                                })
                              }
                            />
                          </FormFieldWrapper>
                        )}
                        <SelectFieldWrapper
                          label={`Soft Cap Type ${plural}`}
                          name={`softCapType-${uid}`}
                        >
                          <Select
                            name={`softCapType-${uid}`}
                            id={`id-softCapType-${uid}`}
                            aria-label={`Soft Cap Type ${plural}`}
                            clearable
                            options={SOFT_CAP_TYPE_OPTIONS}
                            disabled={isEnablingMaxSpend}
                            value={fields.softCapType}
                            onChange={(option: {value: string} | null) =>
                              updateLineItem(uid, {softCapType: option?.value ?? null})
                            }
                          />
                        </SelectFieldWrapper>
                        {poolUid !== undefined && (
                          <FormFieldWrapper
                            label={`Reserved Cost-Per-Event ${plural}`}
                            name={`reservedCpe-${uid}`}
                          >
                            <CpeInput
                              id={`id-reservedCpe-${uid}`}
                              min={0}
                              required={poolReserved(poolUid)}
                              value={fields.reservedCpe}
                              onChange={value =>
                                updateLineItem(uid, {reservedCpe: value})
                              }
                              onBlur={() => formatCpeOnBlur(uid, 'reservedCpe')}
                            />
                          </FormFieldWrapper>
                        )}
                        {isEnablingMaxSpend && (
                          <FormFieldWrapper
                            label={`${budgetName} Cost-Per-Event ${plural}`}
                            name={`paygCpe-${uid}`}
                            help="Leave blank for the package's rate."
                          >
                            <CpeInput
                              id={`id-paygCpe-${uid}`}
                              min={0.00000001}
                              value={fields.paygCpe}
                              onChange={value => updateLineItem(uid, {paygCpe: value})}
                              onBlur={() => formatCpeOnBlur(uid, 'paygCpe')}
                            />
                          </FormFieldWrapper>
                        )}
                      </Fragment>
                    );
                  })}
                  {pools.map(pool => (
                    <FormFieldWrapper
                      key={pool.uid}
                      label={`Reserved Budget for ${pool.plural}`}
                      name={`reserved-${pool.uid}`}
                      help="Monthly reserved budget, in whole dollars"
                    >
                      <DollarInput
                        id={`id-reserved-${pool.uid}`}
                        value={lineItemFields[pool.uid]!.reserved}
                        onChange={value => updateLineItem(pool.uid, {reserved: value})}
                      />
                    </FormFieldWrapper>
                  ))}
                </Fragment>
              )}
            </div>
            <div>
              <SectionHeader
                title="Reserved Volume Prices"
                description="Annual prices for reserved volumes, in whole dollars."
              />
              {[
                ...lineItems.filter(lineItem => !poolUidByLineItemUid.has(lineItem.uid)),
                ...pools,
              ].map(lineItem => (
                <FormFieldWrapper
                  key={lineItem.uid}
                  label={`Price for ${lineItem.plural}`}
                  name={`customPrice-${lineItem.uid}`}
                >
                  <DollarInput
                    id={`id-customPrice-${lineItem.uid}`}
                    required
                    value={lineItemFields[lineItem.uid]!.customPrice}
                    onChange={value => updateLineItem(lineItem.uid, {customPrice: value})}
                  />
                </FormFieldWrapper>
              ))}
              <FormFieldWrapper label="Price for PCSS" name="customPricePcss">
                <DollarInput
                  id="id-customPricePcss"
                  disabled={!deal.plan}
                  required={Boolean(deal.plan)}
                  value={deal.customPricePcss}
                  onChange={value => updateDeal({customPricePcss: value})}
                />
              </FormFieldWrapper>
              <FormFieldWrapper
                label="Annual Contract Value"
                name="customPrice"
                help="Used as a checksum, must be equal to sum of prices above"
              >
                <DollarInput
                  id="id-customPrice"
                  disabled={!isManaged}
                  required={isManaged}
                  value={deal.customPrice}
                  onChange={value => updateDeal({customPrice: value})}
                />
              </FormFieldWrapper>
            </div>
          </Grid>
          <Flex justify="end" gap="md" paddingTop="xl">
            <Button onClick={closeModal}>Cancel</Button>
            <Button type="submit" variant="primary">
              Submit
            </Button>
          </Flex>
        </form>
      </Body>
    </Fragment>
  );
}

function SectionHeader({title, description}: {description: string; title: string}) {
  return (
    <Stack paddingBottom="2xl">
      <Heading as="h5">{title}</Heading>
      <Text size="sm">{description}</Text>
    </Stack>
  );
}

function DollarInput({
  id,
  value,
  onChange,
  disabled,
  required,
}: {
  id: string;
  onChange: (value: number | '') => void;
  value: number | '';
  disabled?: boolean;
  required?: boolean;
}) {
  return (
    <Flex align="center" gap="lg">
      <Text>$</Text>
      <Input
        id={id}
        type="number"
        disabled={disabled}
        required={required}
        value={value}
        onChange={(e: React.ChangeEvent<HTMLInputElement>) =>
          onChange(parseNumber(e.target.value))
        }
      />
    </Flex>
  );
}

function CpeInput({
  id,
  value,
  onChange,
  onBlur,
  min,
  required,
}: {
  id: string;
  min: number;
  onBlur: () => void;
  onChange: (value: string) => void;
  value: string;
  required?: boolean;
}) {
  return (
    <Flex align="center" gap="lg">
      <Text>$</Text>
      <Input
        id={id}
        type="number"
        step={0.00000001}
        min={min}
        max={1}
        required={required}
        value={value}
        onChange={(e: React.ChangeEvent<HTMLInputElement>) => onChange(e.target.value)}
        onBlur={onBlur}
      />
    </Flex>
  );
}
