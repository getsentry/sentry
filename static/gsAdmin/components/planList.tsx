import {useMutation} from '@tanstack/react-query';
import {z} from 'zod';

import {Button} from '@sentry/scraps/button';
import {defaultFormOptions, setFieldErrors, useScrapsForm} from '@sentry/scraps/form';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Heading, Text} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';

import type {DataCategory} from 'sentry/types/core';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {defined} from 'sentry/utils/defined';
import {fetchMutation} from 'sentry/utils/queryClient';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {requestErrorToFieldErrors} from 'sentry/utils/requestError/requestErrorToFieldErrors';
import {toTitleCase} from 'sentry/utils/string/toTitleCase';

import {ticketUrlSchema} from 'admin/components/adminConfirmationModal';
import {ANNUAL} from 'getsentry/constants';
import type {Plan, Subscription} from 'getsentry/types';
import {
  getPlanCategoryName,
  isByteCategory,
  isCheckoutCategory,
} from 'getsentry/utils/dataCategory';
import {formatCurrency} from 'getsentry/utils/formatCurrency';

type Props = {
  onCancel: () => void;
  onSuccess: () => void;
  orgSlug: string;
  /**
   * Every plan in the billing config, used to look up the selected plan even
   * after the billing interval hides it from the selectable list.
   */
  plans: Plan[];
  selectablePlans: Plan[];
  subscription: Subscription;
};

const schema = z.object({
  plan: z.string().min(1, 'Select a plan'),
  reserved: z.record(z.string(), z.number()),
  ticketUrl: ticketUrlSchema,
  notes: z.string(),
});

type FormValues = z.infer<typeof schema>;

const defaultValues: FormValues = {plan: '', reserved: {}, ticketUrl: '', notes: ''};

const reservedVolumeSchema = z.number({error: 'Select a reserved volume'});

type ReservedKey = `reserved${string}`;

type ChangePlanData = {notes: string; plan: string; 'ticket-url': string} & Partial<
  Record<ReservedKey, number>
>;

function getReservedKey(category: string): ReservedKey {
  return `reserved${toTitleCase(category, {allowInnerUpperCase: true})}`;
}

/**
 * Find the closest volume tier in the plan for a given category and current
 * volume, preferring the next higher tier when there is no exact match.
 */
function findClosestTier(
  plan: Plan,
  category: DataCategory,
  currentValue: number
): number | null {
  const tiers = (plan.planCategories[category] ?? [])
    .map(bucket => bucket.events)
    .toSorted((a, b) => a - b);

  if (tiers.includes(currentValue)) {
    return currentValue;
  }
  return tiers.find(tier => tier > currentValue) ?? tiers.at(-1) ?? null;
}

/**
 * Initial reserved volumes for a newly selected plan, based on the
 * subscription's current reserved volumes.
 */
function getInitialReservedVolumes(
  plan: Plan,
  subscription: Subscription
): FormValues['reserved'] {
  const reserved: FormValues['reserved'] = {};
  for (const category of plan.categories) {
    const currentReserved = subscription.categories[category]?.reserved;
    if (!currentReserved || !isCheckoutCategory(category, plan)) {
      continue;
    }
    const closestTier = findClosestTier(plan, category, currentReserved);
    if (closestTier) {
      reserved[category] = closestTier;
    }
  }
  return reserved;
}

function hasReservedVolumeTiers(plan: Plan) {
  return (plan.planCategories.transactions ?? plan.planCategories.spans ?? []).length > 1;
}

export function PlanList({
  orgSlug,
  subscription,
  plans,
  selectablePlans,
  onCancel,
  onSuccess,
}: Props) {
  const mutation = useMutation({
    mutationFn: (data: ChangePlanData) =>
      fetchMutation({
        url: getApiUrl('/customers/$organizationIdOrSlug/subscription/', {
          path: {organizationIdOrSlug: orgSlug},
        }),
        method: 'PUT',
        data,
      }),
    onMutate: () => toast.loading('Updating plan\u2026'),
    onSuccess: (_response, data) => {
      toast.success(`Customer account has been updated with ${JSON.stringify(data)}.`);
      onSuccess();
    },
  });

  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues,
    validators: {onDynamic: schema},
    onSubmit: async ({value, formApi}) => {
      const reserved = Object.fromEntries(
        Object.entries(value.reserved).map(([category, volume]) => [
          getReservedKey(category),
          volume,
        ])
      );
      try {
        await mutation.mutateAsync({
          plan: value.plan,
          ...reserved,
          'ticket-url': value.ticketUrl,
          notes: value.notes,
        });
      } catch (error) {
        if (!(error instanceof RequestError)) {
          toast.error('Unable to change plan');
          return;
        }
        const detail: unknown = error.responseJSON?.detail;
        toast.error(typeof detail === 'string' ? detail : 'Unable to change plan');
        setFieldErrors(formApi, requestErrorToFieldErrors(error, formApi.state.values));
      }
    },
  });

  return (
    <form.AppForm form={form}>
      <Stack gap="xl">
        <form.AppField name="plan">
          {field => (
            <field.RadioGroup
              value={field.state.value}
              onChange={planId => {
                field.handleChange(planId);
                const plan = plans.find(p => p.id === planId);
                form.setFieldValue(
                  'reserved',
                  plan ? getInitialReservedVolumes(plan, subscription) : {}
                );
              }}
            >
              {({Item}) => (
                <field.Layout.Stack label="Plan" required>
                  <Stack gap="md">
                    {selectablePlans.map(plan => (
                      <Item
                        key={plan.id}
                        value={plan.id}
                        description={`${formatCurrency(plan.totalPrice)} / ${
                          plan.billingInterval === ANNUAL ? 'annually' : 'monthly'
                        }`}
                      >
                        <span data-test-id={`change-plan-label-${plan.id}`}>
                          <Text bold>{plan.name}</Text>{' '}
                          <Text variant="muted">— {plan.id}</Text>
                        </span>
                      </Item>
                    ))}
                  </Stack>
                </field.Layout.Stack>
              )}
            </field.RadioGroup>
          )}
        </form.AppField>
        <form.Subscribe selector={state => state.values.plan}>
          {planId => {
            const activePlan = plans.find(p => p.id === planId);
            if (!activePlan || !hasReservedVolumeTiers(activePlan)) {
              return null;
            }
            return (
              <Stack gap="lg">
                <Heading as="h4">Reserved Volumes</Heading>
                {activePlan.categories
                  .filter(category => isCheckoutCategory(category, activePlan))
                  .map(category => {
                    const categoryName = getPlanCategoryName({
                      plan: activePlan,
                      category,
                    });
                    const unit = isByteCategory(category) ? 'GB' : '';
                    const currentReserved = subscription.categories?.[category]?.reserved;
                    return (
                      <form.AppField
                        key={category}
                        name={`reserved.${category}`}
                        validators={{onDynamic: reservedVolumeSchema}}
                      >
                        {field => (
                          <field.Layout.Stack
                            label={unit ? `${categoryName} (${unit})` : categoryName}
                            hintText={
                              defined(currentReserved)
                                ? `Current: ${currentReserved.toLocaleString()} ${unit}`.trim()
                                : 'Current: None'
                            }
                            required
                          >
                            <field.Select
                              value={field.state.value ?? null}
                              onChange={field.handleChange}
                              options={(activePlan.planCategories[category] ?? []).map(
                                bucket => ({
                                  label: bucket.events.toLocaleString(),
                                  value: bucket.events,
                                })
                              )}
                            />
                          </field.Layout.Stack>
                        )}
                      </form.AppField>
                    );
                  })}
              </Stack>
            );
          }}
        </form.Subscribe>
        <form.AppField name="ticketUrl">
          {field => (
            <field.Layout.Stack label="TicketUrl">
              <field.Input
                type="url"
                value={field.state.value}
                onChange={field.handleChange}
              />
            </field.Layout.Stack>
          )}
        </form.AppField>
        <form.AppField name="notes">
          {field => (
            <field.Layout.Stack label="Notes">
              <field.Input
                maxLength={500}
                value={field.state.value}
                onChange={field.handleChange}
              />
            </field.Layout.Stack>
          )}
        </form.AppField>
        <Flex justify="end" gap="md">
          <Button onClick={onCancel}>Cancel</Button>
          <form.SubmitButton variant="danger">Change Plan</form.SubmitButton>
        </Flex>
      </Stack>
    </form.AppForm>
  );
}
