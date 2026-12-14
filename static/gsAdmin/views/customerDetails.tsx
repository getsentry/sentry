import {useState} from 'react';
import {useMutation, useQueryClient, useQuery} from '@tanstack/react-query';
import cloneDeep from 'lodash/cloneDeep';
import some from 'lodash/some';
import moment from 'moment-timezone';

import {openModal} from '@sentry/scraps/modal';
import {toast} from '@sentry/scraps/toast';

import {ErrorBoundary} from 'sentry/components/errorBoundary';
import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {ConfigStore} from 'sentry/stores/configStore';
import type {DataCategory} from 'sentry/types/core';
import {DataCategoryExact} from 'sentry/types/core';
import type {Organization} from 'sentry/types/organization';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {getLocalities} from 'sentry/utils/cells';
import {defined} from 'sentry/utils/defined';
import {getExactDuration} from 'sentry/utils/duration/getExactDuration';
import {OrganizationContext} from 'sentry/utils/organizationContext';
import {fetchMutation} from 'sentry/utils/queryClient';
import type {RequestError} from 'sentry/utils/requestError/requestError';
import {useApi} from 'sentry/utils/useApi';
import {useLocation} from 'sentry/utils/useLocation';
import {useNavigate} from 'sentry/utils/useNavigate';
import {useParams} from 'sentry/utils/useParams';

import {addGiftBudgetAction} from 'admin/components/addGiftBudgetAction';
import {AddGiftEventsAction} from 'admin/components/addGiftEventsAction';
import {triggerAddToStartupProgramModal} from 'admin/components/addToStartupProgramAction';
import {openAdminConfirmModal} from 'admin/components/adminConfirmationModal';
import {CancelSubscriptionAction} from 'admin/components/cancelSubscriptionAction';
import {openChangeAgenticTriageCohortModal} from 'admin/components/changeAgenticTriageCohortModal';
import {triggerChangeBalanceModal} from 'admin/components/changeBalanceAction';
import {openChangeDashboardsParallelLimitModal} from 'admin/components/changeDashboardsParallelLimitModal';
import {triggerChangeDatesModal} from 'admin/components/changeDatesAction';
import {triggerGoogleDomainModal} from 'admin/components/changeGoogleDomainAction';
import {triggerChangePlanAction} from 'admin/components/changePlanAction';
import {CloseAccountInfo} from 'admin/components/closeAccountInfo';
import {CustomerAuditLog} from 'admin/components/customers/customerAuditLog';
import {CustomerCharges} from 'admin/components/customers/customerCharges';
import {CustomerContracts} from 'admin/components/customers/customerContracts';
import {CustomerHistory} from 'admin/components/customers/customerHistory';
import {CustomerIntegrationDebugDetails} from 'admin/components/customers/customerIntegrationDebugDetails';
import {CustomerInvoices} from 'admin/components/customers/customerInvoices';
import {CustomerMembers} from 'admin/components/customers/customerMembers';
import {CustomerOverview} from 'admin/components/customers/customerOverview';
import {CustomerPolicies} from 'admin/components/customers/customerPolicies';
import {CustomerProjects} from 'admin/components/customers/customerProjects';
import {CustomerStats} from 'admin/components/customers/customerStats';
import {CustomerStatsFilters} from 'admin/components/customers/customerStatsFilters';
import {OrganizationStatus} from 'admin/components/customers/organizationStatus';
import {PendingChanges} from 'admin/components/customers/pendingChanges';
import {openUpdateRetentionSettingsModal} from 'admin/components/customers/updateRetentionSettingsModal';
import {deleteBillingMetricHistory} from 'admin/components/deleteBillingMetricHistory';
import type {ActionItem, BadgeItem} from 'admin/components/detailsPage';
import {DetailsPage} from 'admin/components/detailsPage';
import {ForkCustomerAction} from 'admin/components/forkCustomer';
import {triggerGrantLedgerCreditModal} from 'admin/components/grantLedgerCreditAction';
import {ManualPausesTable} from 'admin/components/manualPausesTable';
import {triggerEndPeriodEarlyModal} from 'admin/components/nextBillingPeriodAction';
import {triggerProvisionSubscription} from 'admin/components/provisionSubscriptionAction';
import {refundVercelRequest} from 'admin/components/refundVercelRequestModal';
import {SelectableContainer} from 'admin/components/selectableContainer';
import {SendWeeklyEmailAction} from 'admin/components/sendWeeklyEmailAction';
import {SetContractBillingDayAction} from 'admin/components/setContractBillingDayAction';
import {SetContractPackageAction} from 'admin/components/setContractPackageAction';
import {triggerSimulateLlmUsageModal} from 'admin/components/simulateLlmUsageAction';
import {SponsorshipAction} from 'admin/components/sponsorshipAction';
import {SuspendAccountAction} from 'admin/components/suspendAccountAction';
import {openToggleConsolePlatformsModal} from 'admin/components/toggleConsolePlatformsModal';
import {toggleSpendAllocationModal} from 'admin/components/toggleSpendAllocationModal';
import {TrialSubscriptionAction} from 'admin/components/trialSubscriptionAction';
import {RESERVED_BUDGET_QUOTA} from 'getsentry/constants';
import type {BilledDataCategoryInfo, BillingConfig, Subscription} from 'getsentry/types';
import {
  hasActiveVCFeature,
  isBizPlanFamily,
  isTrial,
  isUnlimitedReserved,
} from 'getsentry/utils/billing';
import {
  getCategoryInfoFromPlural,
  getPlanCategoryName,
} from 'getsentry/utils/dataCategory';

const DEFAULT_ERROR_MESSAGE = 'Unable to update the customer account';

function organizationApiOptions(orgId: string) {
  return apiOptions.as<Organization>()('/organizations/$organizationIdOrSlug/', {
    path: {organizationIdOrSlug: orgId},
    query: {detailed: 0, include_feature_flags: 1},
    staleTime: Infinity,
  });
}

export function CustomerDetails() {
  const {orgId} = useParams<{orgId: string}>();
  const location = useLocation();
  const navigate = useNavigate();

  const api = useApi({persistInFlight: true});
  const queryClient = useQueryClient();
  const subscriptionQueryOptions = apiOptions.as<Subscription>()(
    '/customers/$organizationIdOrSlug/',
    {path: {organizationIdOrSlug: orgId}, staleTime: Infinity}
  );

  const {
    data: subscription,
    refetch: refetchSubscription,
    isError: isErrorSubscription,
    isPending: isPendingSubscription,
  } = useQuery(subscriptionQueryOptions);
  const {
    data: organization,
    refetch: refetchOrganization,
    isError: isErrorOrganization,
    isPending: isPendingOrganization,
  } = useQuery(organizationApiOptions(orgId));
  const billingConfigQueryOptions = apiOptions.as<BillingConfig>()(
    '/customers/$organizationIdOrSlug/billing-config/',
    {path: {organizationIdOrSlug: orgId}, query: {tier: 'all'}, staleTime: Infinity}
  );

  const {
    data: billingConfig,
    refetch: refetchBillingConfig,
    isError: isErrorBillingConfig,
    isPending: isPendingBillingConfig,
  } = useQuery(billingConfigQueryOptions);

  const onUpdateMutation = useMutation({
    mutationFn: (params: Record<string, any>) =>
      api.requestPromise(`/customers/${orgId}/`, {method: 'PUT', data: params}),
    onMutate: () => toast.loading('Saving changes\u2026'),
    onSuccess: (data, variables, _) => {
      toast.success(
        data.message ??
          `Customer account has been updated with ${JSON.stringify(variables)}.`
      );
      queryClient.setQueryData(subscriptionQueryOptions.queryKey, previous =>
        data === undefined
          ? previous
          : {...previous, headers: previous?.headers ?? {}, json: data}
      );
    },
    onError: (error: RequestError) => {
      if (error.status === 400 || error.status === 402) {
        const errors = Object.values(error.responseJSON || {});
        const err = errors.length && errors[0];

        const message =
          typeof err === 'string'
            ? err
            : Array.isArray(err) && err.length && err[0]
              ? err[0]
              : DEFAULT_ERROR_MESSAGE;

        toast.error(message);
      } else {
        toast.error(DEFAULT_ERROR_MESSAGE);
      }
    },
  });

  const onGenerateSpikeProjectionsMutation = useMutation({
    mutationFn: () =>
      fetchMutation({
        url: getApiUrl(
          '/_admin/customers/$organizationIdOrSlug/queue-spike-projection/',
          {path: {organizationIdOrSlug: orgId}}
        ),
        method: 'POST',
      }),
    onSuccess: () => {
      toast.success('Queued spike projection generation task.');
    },
    onError: (error: RequestError) => {
      toast.error(error.message);
    },
  });

  const reloadData = () => {
    refetchSubscription();
    refetchOrganization();
    refetchBillingConfig();
  };

  const onSetTestFlagMutation = useMutation({
    mutationFn: (params: {isTest: boolean; notes?: string}) =>
      fetchMutation<{isTest: boolean}>({
        url: getApiUrl('/_admin/customers/$organizationIdOrSlug/test-flag/', {
          path: {organizationIdOrSlug: orgId},
        }),
        method: 'PUT',
        data: params,
      }),
    onSuccess: async () => {
      await refetchSubscription();
      toast.success('Test organization flag updated.');
    },
    onError: () => {
      toast.error('Could not update the test organization flag. Try again.');
    },
  });

  const onEnableRestrictedMembersMutation = useMutation({
    mutationFn: (params: {notes?: string; ticketURL?: string}) =>
      fetchMutation({
        url: getApiUrl(
          '/_admin/customers/$organizationIdOrSlug/members/enable-restricted/',
          {path: {organizationIdOrSlug: orgId}}
        ),
        method: 'POST',
        data: params,
      }),
    onMutate: () => toast.loading('Enabling restricted members\u2026'),
    onSuccess: () => {
      toast.success('Enabled all members restricted by the member limit.');
    },
    onError: () => {
      toast.error('Could not enable restricted members. Try again.');
    },
  });

  const onToggleBillingPlatformMigrationMutation = useMutation({
    mutationFn: (params: Record<string, any>) =>
      fetchMutation({
        url: getApiUrl(
          '/_admin/customers/$organizationIdOrSlug/billing-platform-migration/',
          {path: {organizationIdOrSlug: orgId}}
        ),
        method: 'POST',
        data: params,
      }),
    onMutate: () => toast.loading('Saving changes\u2026'),
    onSuccess: (_data, variables) => {
      toast.success(
        variables.migrated
          ? 'Marked this org as migrated to the billing platform.'
          : 'Marked this org as not migrated to the billing platform.'
      );
      reloadData();
    },
    onError: (error: RequestError) => {
      const detail = error.responseJSON?.detail;
      toast.error(typeof detail === 'string' ? detail : DEFAULT_ERROR_MESSAGE);
    },
  });

  // CustomerContracts fetches through ResultGrid, outside react-query, so remount
  // it to show the new package.
  const [contractsKey, setContractsKey] = useState(0);

  const onSetContractPackageMutation = useMutation({
    mutationFn: (params: Record<string, any>) =>
      fetchMutation({
        url: getApiUrl('/_admin/customers/$organizationIdOrSlug/contract/package/', {
          path: {organizationIdOrSlug: orgId},
        }),
        method: 'POST',
        data: params,
      }),
    onMutate: () => toast.loading('Saving changes\u2026'),
    onSuccess: (_data, variables) => {
      toast.success(`Set the contract package to ${variables.packageUid}.`);
      reloadData();
      setContractsKey(key => key + 1);
    },
    onError: (error: RequestError) => {
      const packageUidErrors = error.responseJSON?.packageUid;
      const detail =
        error.responseJSON?.detail ??
        (Array.isArray(packageUidErrors) ? packageUidErrors[0] : undefined);
      toast.error(typeof detail === 'string' ? detail : DEFAULT_ERROR_MESSAGE);
    },
  });

  const onSetContractBillingDayMutation = useMutation({
    mutationFn: (params: Record<string, any>) =>
      fetchMutation<{billingPeriodEnd: string; onDemandPeriodEnd: string}>({
        url: getApiUrl('/_admin/customers/$organizationIdOrSlug/contract/billing-day/', {
          path: {organizationIdOrSlug: orgId},
        }),
        method: 'POST',
        data: params,
      }),
    onMutate: () => toast.loading('Saving changes\u2026'),
    onSuccess: (data, variables) => {
      toast.success(
        `Set the billing day to ${variables.billingDayOfMonth}. The on-demand period now ends ${moment(data.onDemandPeriodEnd).format('ll')} and the billing period ends ${moment(data.billingPeriodEnd).format('ll')}.`
      );
      reloadData();
      setContractsKey(key => key + 1);
    },
    onError: (error: RequestError) => {
      const billingDayErrors = error.responseJSON?.billingDayOfMonth;
      const detail =
        error.responseJSON?.detail ??
        (Array.isArray(billingDayErrors) ? billingDayErrors[0] : undefined);
      toast.error(typeof detail === 'string' ? detail : DEFAULT_ERROR_MESSAGE);
    },
  });

  if (isPendingSubscription || isPendingOrganization || isPendingBillingConfig) {
    return <LoadingIndicator />;
  }

  if (isErrorSubscription || isErrorOrganization || isErrorBillingConfig) {
    return <LoadingError onRetry={reloadData} />;
  }

  if (subscription === null || organization === null || billingConfig === null) {
    return null;
  }

  const activeDataType =
    (location.query.dataType as DataCategoryExact) ?? DataCategoryExact.ERROR;

  const userPermissions = ConfigStore.get('user')?.permissions;

  const isBillingAdmin = !!userPermissions?.has?.('billing.admin');

  const hasProvisionPermission = !!userPermissions?.has?.('billing.provision');

  const isPolicyAdmin = !!userPermissions?.has?.('policies.admin');

  const giftCategories = (): Partial<
    Record<
      DataCategory,
      {
        categoryInfo: BilledDataCategoryInfo;
        disabled: boolean;
        displayName: string;
        isReservedBudgetQuota: boolean;
        isUnlimited: boolean;
      }
    >
  > => {
    if (!subscription?.planDetails) {
      return {};
    }
    // We display all plan categories that are giftable (have a freeEventsMultiple),
    // then disable the button if the category cannot be gifted on this particular subscription (ie. unlimited quota).
    // Categories that are not giftable in any state for the subscription are excluded (ie. plan does not include category).
    return Object.fromEntries(
      subscription.planDetails.categories
        .filter(category => {
          const categoryInfo = getCategoryInfoFromPlural(category);
          return categoryInfo?.freeEventsMultiple;
        })
        .map(category => {
          const reserved = subscription.categories?.[category]?.reserved;
          const isUnlimited = isUnlimitedReserved(reserved);
          const isReservedBudgetQuota = reserved === RESERVED_BUDGET_QUOTA;

          // Check why categories are disabled
          const categoryNotExists = !subscription.categories?.[category];
          const categoryInfo = getCategoryInfoFromPlural(category);

          return [
            category,
            {
              disabled: categoryNotExists || isUnlimited || isReservedBudgetQuota,
              displayName: getPlanCategoryName({
                plan: subscription.planDetails,
                category,
                capitalize: false,
                hadCustomDynamicSampling: isReservedBudgetQuota,
              }),
              isUnlimited,
              isReservedBudgetQuota,
              categoryInfo,
            },
          ];
        })
    );
  };

  const handleStatsTypeChange = (dataType: DataCategoryExact) => {
    navigate({pathname: location.pathname, query: {...location.query, dataType}});
  };

  const onForkCustomer = (params: Record<string, any>) => {
    if (params.error) {
      const detail: unknown = params.error.responseJSON?.detail;
      toast.error(typeof detail === 'string' ? detail : DEFAULT_ERROR_MESSAGE);
    } else {
      toast.success('The relocation job has started!');
    }
  };

  const onChangeGoogleDomain = (params: Record<string, any>) => {
    if (params.newDomain) {
      const msg = JSON.stringify(params.newDomain);
      toast.success(`Customer account has been updated with new domain: ${msg}.`);
    } else {
      const msg = JSON.stringify(params.error.responseText);
      toast.error(`Failed to update new domain due to ${msg}.`);
    }
  };

  const onToggleSpendAllocation = ({
    error,
    spendAllocationEnabled,
  }: {
    error: RequestError;
    spendAllocationEnabled: boolean;
  }) => {
    if (error) {
      const msg = JSON.stringify(error.responseText);
      toast.error(`Failed to toggle spend allocations due to ${msg}`);
    } else {
      const clone = cloneDeep(subscription);
      if (clone) {
        clone.spendAllocationEnabled = spendAllocationEnabled;
        queryClient.setQueryData(subscriptionQueryOptions.queryKey, previous => ({
          ...previous,
          headers: previous?.headers ?? {},
          json: clone,
        }));
      }
      toast.success(
        `Spend Allocations has been ${spendAllocationEnabled ? 'enabled' : 'disabled'} for organization.`
      );
    }
  };

  const localityMap = getLocalities().reduce<Record<string, string>>(
    (acc: any, locality) => {
      acc[locality.url] = locality.name;
      return acc;
    },
    {}
  );
  const localityName =
    localityMap[organization?.links.regionUrl || 'unknown'] ?? 'unknown';

  const badges: BadgeItem[] = [
    {
      name: 'Test Organization',
      level: 'warning',
      help: 'This organization is marked for internal testing. Billing is unchanged.',
      visible: subscription.isTest === true,
    },
    {
      name: 'Suspended',
      level: 'danger',
      help: subscription.suspensionReason,
      visible: subscription.isSuspended,
    },
    {
      name: 'OnDemand Disabled',
      help: 'OnDemand has been disabled for this account due to payment failures',
      level: 'warning',
      visible: subscription.onDemandDisabled,
    },
    {
      name: subscription.hasMigratedToBillingPlatform
        ? 'Billing Platform'
        : 'Legacy Billing',
      level: subscription.hasMigratedToBillingPlatform ? 'success' : 'muted',
      help: subscription.hasMigratedToBillingPlatform
        ? 'This org is served by the billing platform.'
        : 'This org is still served by the legacy billing system.',
    },
  ];

  const billingSections = [
    {
      key: 'usage',
      name: 'Usage',
      content: ({Panel}: any) => <CustomerHistory inPanel={Panel} orgId={orgId} />,
    },
    {
      key: 'invoices',
      name: 'Invoices',
      content: ({Panel}: any) => (
        <CustomerInvoices inPanel={Panel} orgId={orgId} region={localityName} />
      ),
    },
    {
      key: 'charges',
      name: 'Charges',
      content: ({Panel}: any) => (
        <CustomerCharges inPanel={Panel} orgId={orgId} region={localityName} />
      ),
    },
  ];

  const billingDetails = (
    <SelectableContainer
      panelTitle="Billing Details"
      dropdownPrefix="Billing"
      sections={billingSections}
    />
  );

  const actionRequiresBillingAdmin = {
    disabled: !isBillingAdmin,
    disabledReason: 'Requires billing admin permissions.',
  };

  const orgFeatures = organization?.features ?? [];
  const hasAdminTestFeatures = orgFeatures.includes('add-billing-metric-usage-admin');
  const hasAdminDeleteBillingMetricHistory = orgFeatures.includes(
    'delete-billing-metric-history-admin'
  );

  // Billing platform trials run in whole UTC days: ending one early stops it at the next
  // 00:00 UTC, and no other subscription trial can start while it runs.
  const now = moment.utc();
  const isPlatformTrial =
    subscription.hasMigratedToBillingPlatform && isTrial(subscription);
  const trialStopsAt = subscription.trialEnd ? moment.utc(subscription.trialEnd) : null;
  const trialStopsAtLabel = trialStopsAt
    ? `${trialStopsAt.format('MMM D, YYYY HH:mm')} UTC`
    : 'the end of its last day';
  // An exact duration, because a rounded one ("in a day") can't tell tonight from
  // tomorrow night.
  const timeUntilTrialStops = trialStopsAt
    ? getExactDuration(Math.ceil(trialStopsAt.diff(now, 'seconds') / 60) * 60)
    : null;
  const platformTrialEndsTonight =
    isPlatformTrial &&
    trialStopsAt !== null &&
    !trialStopsAt.isAfter(now.clone().add(1, 'day').startOf('day'));
  // The page was loaded before 00:00 UTC, and the trial has stopped since.
  const platformTrialHasStopped =
    platformTrialEndsTonight && trialStopsAt !== null && !trialStopsAt.isAfter(now);

  let endTrialEarlyDisabledReason = 'This account is not on trial.';
  if (platformTrialHasStopped) {
    endTrialEarlyDisabledReason = `This trial stopped at ${trialStopsAtLabel}. Reload the page.`;
  } else if (platformTrialEndsTonight) {
    endTrialEarlyDisabledReason = `This trial already stops at ${trialStopsAtLabel}, in ${timeUntilTrialStops}.`;
  }

  let startEnterpriseTrialDisabledReason = 'Already on an enterprise trial.';
  if (subscription.isPartner) {
    startEnterpriseTrialDisabledReason = 'This account is managed by a third-party.';
  } else if (isPlatformTrial && !subscription.isEnterpriseTrial) {
    if (platformTrialHasStopped) {
      startEnterpriseTrialDisabledReason = `The current trial stopped at ${trialStopsAtLabel}. Reload the page to start the enterprise trial.`;
    } else if (platformTrialEndsTonight) {
      startEnterpriseTrialDisabledReason = `Available once the current trial stops at ${trialStopsAtLabel}, in ${timeUntilTrialStops}.`;
    } else {
      startEnterpriseTrialDisabledReason = `Another trial runs until ${trialStopsAtLabel}, in ${timeUntilTrialStops}. End it early, then start the enterprise trial after the next 00:00 UTC.`;
    }
  }

  const endTrialEarlyHelp = subscription.hasMigratedToBillingPlatform
    ? 'End the current trial at the next 00:00 UTC. Billing platform trials cannot end sooner.'
    : 'End the current trial immediately.';
  const testFlagName = subscription.isTest
    ? 'Remove test organization flag'
    : 'Mark as test organization';
  const billingMigrationName = subscription.hasMigratedToBillingPlatform
    ? '[Do Not Use] Unmigrate from Billing Platform'
    : '[Do Not Use] Migrate to Billing Platform';
  const billingMigrationHelp = subscription.hasMigratedToBillingPlatform
    ? 'Mark this org as not migrated to the billing platform.'
    : 'Mark this org as migrated to the billing platform.';
  const onDemandBillingName = subscription.onDemandInvoiced
    ? 'Disable On Demand Billing'
    : 'Enable On Demand Billing';
  const onDemandBillingHelp = subscription.onDemandInvoiced
    ? "Current on demand usage will be invoiced and the next billing period's on demand maximum will be $0."
    : "Enables separate invoices for on demand events (charged to the customer's default card).";

  return (
    <ErrorBoundary>
      <DetailsPage
        rootName="Customers"
        name={subscription.name}
        badges={badges}
        actions={[
          {
            key: 'allowTrial',
            name: 'Allow Trial',
            help: 'Allow this account to opt-in to a trial period.',
            visible: !subscription.canTrial && !isTrial(subscription),
            onAction: () =>
              openAdminConfirmModal({
                header: 'Allow Trial',
                modalSpecificContent: 'Allow this account to opt-in to a trial period.',
                onConfirm: params => onUpdateMutation.mutate({...params, canTrial: true}),
              }),
          },
          {
            key: 'endTrialEarly',
            name: 'End Trial Tomorrow',
            help: endTrialEarlyHelp,
            disabled: !isTrial(subscription) || platformTrialEndsTonight,
            disabledReason: endTrialEarlyDisabledReason,
            onAction: () =>
              openAdminConfirmModal({
                header: 'End Trial Tomorrow',
                modalSpecificContent: endTrialEarlyHelp,
                onConfirm: params =>
                  onUpdateMutation.mutate({...params, endTrialEarly: true}),
              }),
          },
          {
            key: 'convertToSponsored',
            name: subscription.isSponsored
              ? 'Change Sponsorship'
              : 'Convert to Sponsored',
            help: subscription.isSponsored
              ? "Change or remove this account's sponsorship."
              : 'Convert this account to a sponsored plan (e.g. education, open source).',
            disabled: subscription.isPartner,
            disabledReason: 'Partner accounts cannot be put on sponsored plans',
            onAction: () =>
              openModal(deps => (
                <SponsorshipAction
                  {...deps}
                  subscription={subscription}
                  onConfirm={params => onUpdateMutation.mutateAsync(params)}
                />
              )),
          },
          {
            key: 'clearPendingChanges',
            name: 'Clear Pending Changes',
            help: 'Remove pending subscription changes.',
            visible: !!subscription.pendingChanges,
            onAction: () =>
              openAdminConfirmModal({
                header: 'Clear Pending Changes',
                modalSpecificContent: 'Remove pending subscription changes.',
                onConfirm: params =>
                  onUpdateMutation.mutate({...params, clearPendingChanges: true}),
              }),
          },
          {
            key: 'clearPendingPayg',
            name: 'Clear Pending Pay-as-you-go',
            help: 'Remove pending pay-as-you-go budget changes, keeping other pending changes.',
            visible: !!subscription.pendingChanges,
            onAction: () =>
              openAdminConfirmModal({
                header: 'Clear Pending Pay-as-you-go',
                modalSpecificContent:
                  'Remove pending pay-as-you-go budget changes, keeping other pending changes.',
                onConfirm: params =>
                  onUpdateMutation.mutate({...params, clearPendingPayg: true}),
              }),
            ...actionRequiresBillingAdmin,
          },
          {
            key: 'changeBalance',
            name: 'Add or Remove Credit',
            help: 'Add or remove credit from this account.',
            onAction: () =>
              triggerChangeBalanceModal({orgId, subscription, onSuccess: reloadData}),
            ...actionRequiresBillingAdmin,
          },
          {
            key: 'addToStartupProgram',
            name: 'Add to Startup Program',
            help: 'Add credit for the Sentry for Startups program.',
            onAction: () =>
              triggerAddToStartupProgramModal({
                orgId,
                subscription,
                onSuccess: reloadData,
              }),
            ...actionRequiresBillingAdmin,
          },
          {
            key: 'grantLedgerCredit',
            name: 'Grant Ledger Credit',
            help: 'Add free credit to a credit-only line item, such as Seer credits.',
            onAction: () => triggerGrantLedgerCreditModal({orgId, onSuccess: reloadData}),
            ...actionRequiresBillingAdmin,
          },
          {
            key: 'setTestFlag',
            name: testFlagName,
            help: 'Change the internal test marker',
            disabled:
              subscription.isTest === undefined || onSetTestFlagMutation.isPending,
            disabledReason: 'The test flag is unavailable or an update is in progress.',
            onAction: () =>
              openAdminConfirmModal({
                header: testFlagName,
                modalSpecificContent: 'Change the internal test marker',
                confirmText: subscription.isTest ? 'Remove test flag' : 'Mark as test',
                showTicketURL: false,
                onConfirm: ({notes}) =>
                  onSetTestFlagMutation.mutate({notes, isTest: !subscription.isTest}),
              }),
          },
          {
            key: 'toggleBillingPlatformMigration',
            name: billingMigrationName,
            help: billingMigrationHelp,
            onAction: () =>
              openAdminConfirmModal({
                header: billingMigrationName,
                modalSpecificContent: billingMigrationHelp,
                onConfirm: params =>
                  onToggleBillingPlatformMigrationMutation.mutate({
                    ...params,
                    migrated: !subscription.hasMigratedToBillingPlatform,
                  }),
              }),
          },
          {
            key: 'recreateBillingPlatformModels',
            name: 'Recreate Billing Platform Models',
            help: 'Delete this org’s billing platform models and recreate them from the legacy subscription state.',
            onAction: () =>
              openAdminConfirmModal({
                header: 'Recreate Billing Platform Models',
                modalSpecificContent:
                  'Delete this org’s billing platform models and recreate them from the legacy subscription state.',
                priority: 'danger',
                confirmText: 'Recreate Billing Platform Models',
                onConfirm: params =>
                  onUpdateMutation.mutate({
                    ...params,
                    recreateBillingPlatformModels: true,
                  }),
              }),
          },
          {
            key: 'setContractPackage',
            name: 'Set Contract Package',
            help: 'Move the current billing platform contract to another package immediately.',
            visible: subscription.hasMigratedToBillingPlatform,
            onAction: () =>
              openModal(deps => (
                <SetContractPackageAction
                  {...deps}
                  onConfirm={params => onSetContractPackageMutation.mutateAsync(params)}
                />
              )),
            ...actionRequiresBillingAdmin,
          },
          {
            key: 'setContractBillingDay',
            name: 'Set Billing Day',
            help: 'Move the current billing platform contract to a new billing day of month. The on-demand and billing periods end on the new day.',
            visible: subscription.hasMigratedToBillingPlatform,
            onAction: () =>
              openModal(deps => (
                <SetContractBillingDayAction
                  {...deps}
                  onConfirm={params =>
                    onSetContractBillingDayMutation.mutateAsync(params)
                  }
                />
              )),
            ...actionRequiresBillingAdmin,
          },
          {
            key: 'convertToSelfServe',
            name: 'Convert to self-serve',
            help: 'Cancel subscription and convert to self-serve.',
            visible:
              !subscription.isPartner &&
              subscription.isFree &&
              !subscription.canSelfServe,
            onAction: () =>
              openAdminConfirmModal({
                header: 'Convert to self-serve',
                modalSpecificContent: 'Cancel subscription and convert to self-serve.',
                onConfirm: params => onUpdateMutation.mutate({...params, cancel: true}),
              }),
            ...actionRequiresBillingAdmin,
          },
          {
            key: 'terminateContract',
            name: 'Terminate Contract',
            help: 'Terminate the contract (charges an early termination fee for contracts with 3 or more months remaining).',
            visible:
              subscription.billingInterval === 'annual' &&
              subscription.canCancel &&
              !subscription.cancelAtPeriodEnd,
            onAction: () =>
              openAdminConfirmModal({
                header: 'Terminate Contract',
                modalSpecificContent:
                  'Terminate the contract (charges an early termination fee for contracts with 3 or more months remaining).',
                onConfirm: params =>
                  onUpdateMutation.mutate({...params, terminateContract: true}),
              }),
            ...actionRequiresBillingAdmin,
          },
          {
            key: 'changeOnDemandBilling',
            name: onDemandBillingName,
            help: onDemandBillingHelp,
            visible:
              subscription.type === 'invoiced' &&
              !!subscription.paymentSource &&
              !subscription.onDemandInvoicedManual,
            onAction: () =>
              openAdminConfirmModal({
                header: onDemandBillingName,
                modalSpecificContent: onDemandBillingHelp,
                onConfirm: params =>
                  onUpdateMutation.mutate({
                    ...params,
                    onDemandInvoiced: !subscription.onDemandInvoiced,
                  }),
              }),
            ...actionRequiresBillingAdmin,
          },
          {
            key: 'suspendAccount',
            name: 'Suspend Account',
            help: 'Suspend this account for abuse.',
            visible: !subscription.isSuspended,
            // SuspendAccountAction provides its own confirmation dialog.
            onAction: () =>
              openModal(deps => (
                <SuspendAccountAction
                  {...deps}
                  onConfirm={params =>
                    onUpdateMutation.mutateAsync({...params, suspended: true})
                  }
                />
              )),
          },
          {
            key: 'unsuspendAccount',
            name: 'Unsuspend Account',
            help: 'Remove the suspension on this account.',
            visible: subscription.isSuspended,
            onAction: () =>
              openAdminConfirmModal({
                header: 'Unsuspend Account',
                modalSpecificContent: 'Remove the suspension on this account.',
                onConfirm: params =>
                  onUpdateMutation.mutate({...params, suspended: false}),
              }),
          },
          {
            key: 'startEnterpriseTrial',
            name: 'Start Enterprise Trial',
            help: 'Start enterprise trial with capped event limits (includes SSO).',
            // Enterprise trials from admin are only offered on free/developer plans.
            visible: subscription.isFree,
            disabled:
              subscription.isPartner || subscription.isEnterpriseTrial || isPlatformTrial,
            disabledReason: startEnterpriseTrialDisabledReason,
            onAction: () =>
              openModal(deps => (
                <TrialSubscriptionAction
                  {...deps}
                  subscription={subscription}
                  startEnterpriseTrial
                  onConfirm={params => onUpdateMutation.mutateAsync(params)}
                />
              )),
          },
          {
            key: 'startTrial',
            name: isTrial(subscription) ? 'Extend Trial' : 'Start Trial',
            help: 'Start or extend a trial for this account. Starting a trial on a paid plan will not change quota limits and will only enable business features.',
            onAction: () =>
              openModal(deps => (
                <TrialSubscriptionAction
                  {...deps}
                  subscription={subscription}
                  onConfirm={params => onUpdateMutation.mutateAsync(params)}
                />
              )),
          },
          {
            key: 'enableRestrictedMembers',
            name: 'Enable Restricted Members',
            help: 'Remove the member-limit restriction from every member of this organization.',
            onAction: () =>
              openAdminConfirmModal({
                header: 'Enable Restricted Members',
                modalSpecificContent:
                  'Remove the member-limit restriction from every member of this organization.',
                confirmText: 'Enable Members',
                onConfirm: params => onEnableRestrictedMembersMutation.mutate(params),
              }),
            ...actionRequiresBillingAdmin,
          },
          {
            key: 'changeDates',
            name: 'Change Dates',
            // TODO(billing): Should we start calling On-Demand periods "Pay-as-you-go" periods?
            help: 'Change the contract and on-demand period dates.',
            visible: hasAdminTestFeatures,
            onAction: () =>
              triggerChangeDatesModal({orgId, subscription, onSuccess: reloadData}),
          },
          {
            key: 'endPeriodEarly',
            name: 'End Billing Period Immediately',
            help: 'End the current period immediately and start a new one.',
            visible: hasAdminTestFeatures,
            onAction: () =>
              triggerEndPeriodEarlyModal({orgId, subscription, onSuccess: reloadData}),
          },
          {
            key: 'changePlan',
            name: 'Change Plan',
            help: 'Upgrade (or downgrade) this subscription.',
            disabled:
              // Enabling admin to modify NT for partnership support
              subscription.partner?.partnership.id !== 'NT' &&
              (subscription.partner?.isActive || !subscription.paymentSource?.last4),
            disabledReason: subscription.partner?.isActive
              ? 'This account is managed by a third-party.'
              : 'No payment method on file.',
            onAction: () =>
              triggerChangePlanAction({
                organization,
                subscription,
                partnerPlanId: subscription.partner?.isActive
                  ? subscription.planDetails.id
                  : null,
                onSuccess: reloadData,
              }),
          },
          {
            key: 'closeAccount',
            name: 'Close Account',
            help: 'Close the account, and remove all data.',
            onAction: () =>
              openAdminConfirmModal({
                header: 'Close Account',
                priority: 'danger',
                confirmText: 'Close Account',
                modalSpecificContent: <CloseAccountInfo />,
                onConfirm: params => onUpdateMutation.mutate({...params, orgClose: true}),
              }),
          },
          {
            key: 'forkCustomer',
            name: 'Fork Customer',
            help: "Duplicate of this customer's metadata in a different region.",
            onAction: () =>
              openAdminConfirmModal({
                header: 'Fork Customer',
                priority: 'danger',
                confirmText: 'Fork Customer into Another Region',
                renderModalSpecificContent: deps => (
                  <ForkCustomerAction organization={organization} {...deps} />
                ),
                onConfirm: params => onForkCustomer({...params, cancel: true}),
              }),
          },
          {
            key: 'cancelSubscription',
            name: 'Cancel Subscription',
            help: 'Downgrade the subscription to free.',
            onAction: () =>
              openAdminConfirmModal({
                header: 'Cancel Subscription',
                priority: 'danger',
                confirmText: 'Cancel Subscription',
                renderModalSpecificContent: deps => (
                  <CancelSubscriptionAction subscription={subscription} {...deps} />
                ),
                onConfirm: params => onUpdateMutation.mutate({...params, cancel: true}),
              }),
          },
          {
            key: 'provisionSubscription',
            name: 'Provision Subscription',
            help: 'Schedule changes to this subscription now or at a future date.',
            disabled: !isBillingAdmin || !hasProvisionPermission,
            disabledReason: isBillingAdmin
              ? 'Requires provisioning permissions.'
              : 'Requires billing admin permissions.',
            onAction: () =>
              triggerProvisionSubscription({
                orgId,
                subscription,
                billingConfig,
                onSuccess: reloadData,
              }),
          },
          {
            key: 'toggleSpendAllocations',
            name: 'Toggle Spend Allocations',
            help: 'Enable or disable the spend allocation organization option.',
            disabled:
              !orgFeatures.includes('spend-allocations') &&
              !isBizPlanFamily(subscription.planDetails),
            disabledReason:
              'Spend Allocations can only be enabled for Business and Enterprise plans.',
            onAction: () =>
              toggleSpendAllocationModal({
                orgId,
                spendAllocationEnabled: subscription.spendAllocationEnabled,
                onUpdated: onToggleSpendAllocation,
              }),
          },
          {
            key: 'generateSpikeProjections',
            name: 'Generate Spike Projections',
            help: 'Generate spike projections for all eligible SKUs for all projects for the next 7 days.',
            disabled: !isBillingAdmin,
            onAction: () =>
              openAdminConfirmModal({
                header: 'Generate Spike Projections',
                modalSpecificContent:
                  'Generate spike projections for all eligible SKUs for all projects for the next 7 days.',
                onConfirm: () => onGenerateSpikeProjectionsMutation.mutate(),
              }),
          },
          {
            key: 'changeGoogleDomain',
            name: 'Change Google Domain',
            help: 'Swap or add a Google Domain.',
            onAction: () =>
              triggerGoogleDomainModal({orgId, onUpdated: onChangeGoogleDomain}),
          },
          {
            key: 'sendWeeklyReport',
            name: 'Send Weekly Report',
            help: 'Send a weekly report to one or all members of this organization',
            onAction: () =>
              openModal(deps => <SendWeeklyEmailAction {...deps} orgId={orgId} />),
          },
          {
            key: 'confirmMSAUpdatedForDataConsent',
            name: 'Confirm MSA Updated for Data Consent',
            help: "Confirm that customer's MSA has been updated.",
            visible: defined(subscription.msaUpdatedForDataConsent),
            disabled: !isPolicyAdmin,
            disabledReason: 'Requires policies:admin permissions.',
            onAction: () => onUpdateMutation.mutate({msaUpdatedForDataConsent: true}),
          },
          ...Object.entries(giftCategories()).map<ActionItem>(
            ([
              dataCategory,
              {displayName, disabled, isUnlimited, isReservedBudgetQuota, categoryInfo},
            ]) => ({
              key: `gift-${dataCategory}`,
              name: `Gift ${displayName}`,
              help: `Give free ${displayName} for the current billing period.`,
              disabled,
              disabledReason: isUnlimited
                ? 'Cannot gift to unlimited quota.'
                : isReservedBudgetQuota
                  ? 'Gift to the reserved budget'
                  : `Plan does not support gifted ${displayName}.`,
              onAction: () =>
                openModal(deps => (
                  <AddGiftEventsAction
                    {...deps}
                    billedCategoryInfo={categoryInfo}
                    dataCategory={dataCategory as DataCategory}
                    displayName={displayName}
                    subscription={subscription}
                    onConfirm={params => onUpdateMutation.mutateAsync(params)}
                  />
                )),
            })
          ),
          {
            key: 'addGiftBudgetAction',
            name: 'Gift to reserved budget',
            help: 'Select a reserved budget and gift it free dollars for the current billing period.',
            visible:
              (subscription.reservedBudgets?.length ?? 0) > 0 &&
              some(subscription.reservedBudgets, budget => budget.reservedBudget > 0),
            onAction: () => {
              addGiftBudgetAction({onSuccess: reloadData, organization, subscription});
            },
          },
          {
            key: 'simulateLlmUsage',
            name: 'Simulate LLM usage',
            help: 'Record LLM usage without calling an LLM. test_paid usage is billed, so refund it afterwards.',
            onAction: () => triggerSimulateLlmUsageModal({orgId, onSuccess: reloadData}),
          },
          {
            key: 'deleteBillingMetricHistory',
            name: 'Delete Billing Metric History',
            help: 'Delete billing metric history for a specific data category.',
            visible: hasAdminDeleteBillingMetricHistory,
            onAction: () =>
              deleteBillingMetricHistory({onSuccess: reloadData, organization}),
          },
          {
            key: 'refundVercel',
            name: 'Vercel Refund',
            help: 'Send request to Vercel to initiate a refund for a given invoice.',
            visible: subscription.isSelfServePartner && hasActiveVCFeature(organization),
            onAction: () => refundVercelRequest({onSuccess: reloadData, subscription}),
          },
          {
            key: 'toggleConsolePlatforms',
            name: 'Toggle Console Platforms',
            help: 'Enable or disable a console platform for this organization.',
            onAction: () => {
              openToggleConsolePlatformsModal({organization, onSuccess: reloadData});
            },
          },
          {
            key: 'updateRetentions',
            name: 'Update Retentions',
            help: 'Change the retention policy settings for a specific data category.',
            onAction: () => {
              openUpdateRetentionSettingsModal({
                organization,
                subscription,
                onSuccess: reloadData,
              });
            },
          },
          {
            key: 'changeDashboardsParallelLimit',
            name: 'Change Dashboard Parallel Query Limit',
            help: 'Adjust how many dashboard widget queries can run in parallel for this organization.',
            onAction: () => {
              openChangeDashboardsParallelLimitModal({
                organization,
                onSuccess: reloadData,
              });
            },
          },
          {
            key: 'changeAgenticTriageCohort',
            name: 'Change Agentic Triage Cohort',
            help: 'Force the agentic triage (night shift) cohort used to gate and bill Seer agentic triage for this organization.',
            onAction: () => {
              openChangeAgenticTriageCohortModal({organization, onSuccess: reloadData});
            },
          },
        ]}
        sections={[
          {
            noPanel: true,
            content: <OrganizationStatus orgStatus={subscription.orgStatus} />,
          },
          {
            visible: !!subscription.pendingChanges,
            content: (
              <OrganizationContext value={organization}>
                <PendingChanges subscription={subscription} />
              </OrganizationContext>
            ),
          },
          {
            content: (
              <CustomerOverview
                updateMutation={onUpdateMutation}
                customer={subscription}
                organization={organization}
              />
            ),
          },
          {
            noPanel: true,
            content: (
              <CustomerStatsFilters
                dataType={activeDataType}
                onChange={handleStatsTypeChange}
                onDemandPeriodStart={subscription.onDemandPeriodStart}
                onDemandPeriodEnd={subscription.onDemandPeriodEnd}
                organization={organization}
              />
            ),
          },
          {
            name: 'Usage Stats',
            content: (
              <CustomerStats
                dataType={activeDataType}
                orgSlug={orgId}
                onDemandPeriodStart={subscription.onDemandPeriodStart}
                onDemandPeriodEnd={subscription.onDemandPeriodEnd}
              />
            ),
          },
          {noPanel: true, content: <CustomerMembers orgId={orgId} />},
          {noPanel: true, content: <CustomerProjects orgId={orgId} />},
          {noPanel: true, content: <CustomerIntegrationDebugDetails orgId={orgId} />},
          {
            noPanel: true,
            visible: subscription.hasMigratedToBillingPlatform,
            content: <CustomerContracts key={contractsKey} orgId={orgId} />,
          },
          {noPanel: true, content: billingDetails},
          {noPanel: true, content: <ManualPausesTable orgId={orgId} />},
          {noPanel: true, content: <CustomerPolicies orgId={orgId} />},
          {
            name: 'Admin Audit Log',
            content: <CustomerAuditLog targetId={organization.id} orgSlug={orgId} />,
          },
        ]}
      />
    </ErrorBoundary>
  );
}
