import {useState} from 'react';
import {useQuery} from '@tanstack/react-query';

import {Flex, Stack} from '@sentry/scraps/layout';
import {openModal, type ModalRenderProps} from '@sentry/scraps/modal';
import {SegmentedControl} from '@sentry/scraps/segmentedControl';

import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import type {Organization} from 'sentry/types/organization';
import {apiOptions} from 'sentry/utils/api/apiOptions';

import {PlanList} from 'admin/components/planList';
import {ANNUAL, BillingConfigTier, MONTHLY} from 'getsentry/constants';
import type {BillingConfig, Subscription} from 'getsentry/types';

type Props = {
  onSuccess: () => void;
  organization: Organization;
  partnerPlanId: string | null;
  subscription: Subscription;
} & ModalRenderProps;

function ChangePlanAction({
  subscription,
  organization,
  partnerPlanId,
  onSuccess,
  closeModal,
}: Props) {
  const [billingInterval, setBillingInterval] = useState(MONTHLY);
  const orgId = organization.slug;
  const {
    data: configs,
    isPending,
    isError,
  } = useQuery(
    apiOptions.as<BillingConfig>()('/customers/$organizationIdOrSlug/billing-config/', {
      path: {organizationIdOrSlug: orgId},
      query: {tier: BillingConfigTier.ALL},
      // TODO(isabella): pass billing config from customerDetails
      staleTime: Infinity,
    })
  );

  if (isPending) {
    return <LoadingIndicator />;
  }

  if (isError) {
    return <LoadingError />;
  }

  const selectablePlans = configs.planList.filter(
    plan =>
      plan.totalPrice &&
      plan.userSelectable &&
      plan.billingInterval === billingInterval &&
      // Plan id on partner sponsored subscriptions is not modifiable so only
      // including the existing plan in the list
      (partnerPlanId === null || partnerPlanId === plan.id)
  );

  // Plan for partner sponsored subscriptions is not modifiable so skipping
  // the navigation that will allow modifying the billing cycle
  const header = partnerPlanId ? null : (
    <Flex>
      <SegmentedControl
        aria-label="Billing interval"
        value={billingInterval}
        onChange={setBillingInterval}
      >
        <SegmentedControl.Item key={MONTHLY}>Monthly</SegmentedControl.Item>
        <SegmentedControl.Item key={ANNUAL}>Annual (Upfront)</SegmentedControl.Item>
      </SegmentedControl>
    </Flex>
  );

  return (
    <Stack gap="xl">
      {header}
      <PlanList
        orgSlug={orgId}
        subscription={subscription}
        plans={configs.planList}
        selectablePlans={selectablePlans}
        onCancel={closeModal}
        onSuccess={() => {
          closeModal();
          onSuccess();
        }}
      />
    </Stack>
  );
}

type Options = {
  onSuccess: () => void;
  organization: Organization;
  partnerPlanId: string | null;
  subscription: Subscription;
};

export const triggerChangePlanAction = (opts: Options) =>
  openModal(deps => <ChangePlanAction {...deps} {...opts} />);
