import {Fragment, lazy} from 'react';

import {LazyLoad} from 'sentry/components/lazyLoad';
import {Placeholder} from 'sentry/components/placeholder';
import {makeLazyloadComponent as make} from 'sentry/makeLazyloadComponent';
import {registerOverride} from 'sentry/overrideRegistry';
import type {Overrides} from 'sentry/types/overrides';
import {SUPERUSER_MARQUEE_HEIGHT} from 'sentry/views/navigation/constants';

import {DisabledSelectorItems} from 'getsentry/components/features/disabledSelectorItems';
import {FeedbackInit} from 'getsentry/components/feedbackInit';
import {InviteMembersButtonCustomization} from 'getsentry/components/inviteMembersButtonCustomization';
import {OrganizationHeader} from 'getsentry/components/organizationHeader';
import {PrimaryNavSeerConfigReminder} from 'getsentry/components/primaryNavSeerConfigReminder';
import {ReplayInit} from 'getsentry/components/replayInit';
import {shouldExcludeOrg} from 'getsentry/components/superuser/shouldExcludeOrg';
import {useSubscription} from 'getsentry/hooks/useSubscription';
import {analyticsInitUser} from 'getsentry/overrides/analyticsInitUser';
import {DashboardsLimitProvider} from 'getsentry/overrides/dashboardsLimit';
import {DisabledMemberTooltip} from 'getsentry/overrides/disabledMemberTooltip';
import {handleGuideUpdate} from 'getsentry/overrides/handleGuideUpdate';
import {handleMonitorCreated} from 'getsentry/overrides/handleMonitorCreated';
import {legacyOrganizationRedirectRoutes} from 'getsentry/overrides/legacyOrganizationRedirectRoutes';
import {getOrgRoles} from 'getsentry/overrides/organizationRoles';
import {rootRoutes} from 'getsentry/overrides/rootRoutes';
import {
  seerSettingsRoutes,
  seerProjectSettingsRoutes,
} from 'getsentry/overrides/seerSettingsRoutes';
import {statsRoutes} from 'getsentry/overrides/statsRoutes';
import {subscriptionSettingsRoutes} from 'getsentry/overrides/subscriptionSettingsRoutes';
import {useBillingNavigationConfig} from 'getsentry/overrides/useBillingNavigationConfig';
import {useDashboardDatasetRetentionLimit} from 'getsentry/overrides/useDashboardDatasetRetentionLimit';
import {useExperiment} from 'getsentry/overrides/useExperiment';
import {useMetricDetectorLimit} from 'getsentry/overrides/useMetricDetectorLimit';
import {useReplayForCriticalFlow} from 'getsentry/overrides/useReplayForCriticalFlow';
import {useScmFeatureMeta} from 'getsentry/overrides/useScmFeatureMeta';
import {rawTrackAnalyticsEvent} from 'getsentry/utils/rawTrackAnalyticsEvent';
import {hasPerformance, isBizPlanFamily} from 'getsentry/utils/subscriptionChecks';

import {useButtonTracking} from './overrides/useButtonTracking';
import {useGetMaxRetentionDays} from './overrides/useGetMaxRetentionDays';
import {
  useDefaultMaxPickableDays,
  useMaxPickableDays,
} from './overrides/useMaxPickableDays';
import {useRouteActivatedHook} from './overrides/useRouteActivatedHook';

const PartnershipAgreement = lazy(() => import('getsentry/views/partnershipAgreement'));
const DisabledDiscover2Page = lazy(
  () => import('./components/features/disabledDiscover2Page')
);

const DisabledAlertsPage = lazy(() => import('./components/features/disabledAlertsPage'));

// Overrides that are not needed for the initial render are fetched the first
// time they render. Only do this for components that do not wrap children,
// the fallback replaces them until the chunk loads.
//
// Banners and alerts pass NO_LOADER so they do not flash a loading indicator
// (LazyLoad shows its default indicator when no fallback is given).
const NO_LOADER = <Fragment />;

const EnhancedOrganizationStats = make(() =>
  import('getsentry/overrides/spendVisibility/enhancedIndex').then(module => ({
    default: module.EnhancedOrganizationStats,
  }))
);
const AiSetupDataConsent = make(() =>
  import('getsentry/components/ai/AiSetupDataConsent').then(module => ({
    default: module.AiSetupDataConsent,
  }))
);
const CronsBillingBanner = make(
  () =>
    import('getsentry/components/crons/cronsBillingBanner').then(module => ({
      default: module.CronsBillingBanner,
    })),
  NO_LOADER
);
const DataConsentBanner = make(
  () =>
    import('getsentry/components/dataConsentBanner').then(module => ({
      default: module.DataConsentBanner,
    })),
  NO_LOADER
);
const DisabledMemberView = make(() =>
  import('getsentry/overrides/disabledMemberView').then(module => ({
    default: module.DisabledMemberView,
  }))
);
const FirstPartyIntegrationAdditionalCTA = make(
  () =>
    import('getsentry/overrides/firstPartyIntegrationAdditionalCTA').then(module => ({
      default: module.FirstPartyIntegrationAdditionalCTA,
    })),
  NO_LOADER
);
const FirstPartyIntegrationAlertHook = make(
  () =>
    import('getsentry/overrides/firstPartyIntegrationAlertHook').then(module => ({
      default: module.FirstPartyIntegrationAlertHook,
    })),
  NO_LOADER
);
const MemberInviteModalCustomization = make(() =>
  import('getsentry/components/memberInviteModalCustomization').then(module => ({
    default: module.MemberInviteModalCustomization,
  }))
);
const MemberListHeader = make(
  () =>
    import('getsentry/overrides/memberListHeader').then(module => ({
      default: module.MemberListHeader,
    })),
  NO_LOADER
);
const MetricAlertQuotaIcon = make(
  () =>
    import('getsentry/components/metricAlertQuotaMessage').then(module => ({
      default: module.MetricAlertQuotaIcon,
    })),
  NO_LOADER
);
const MetricAlertQuotaMessage = make(
  () =>
    import('getsentry/components/metricAlertQuotaMessage').then(module => ({
      default: module.MetricAlertQuotaMessage,
    })),
  NO_LOADER
);
const OrganizationMembershipSettingsForm = make(() =>
  import('getsentry/overrides/organizationMembershipSettingsForm').then(module => ({
    default: module.OrganizationMembershipSettingsForm,
  }))
);
const OrgStatsBanner = make(
  () =>
    import('getsentry/overrides/orgStatsBanner').then(module => ({
      default: module.OrgStatsBanner,
    })),
  NO_LOADER
);
const OrgStatsProfilingBanner = make(
  () =>
    import('getsentry/overrides/orgStatsProfilingBanner').then(module => ({
      default: module.OrgStatsProfilingBanner,
    })),
  NO_LOADER
);
const ProductSelectionAvailability = make(() =>
  import('getsentry/components/productSelectionAvailability').then(module => ({
    default: module.ProductSelectionAvailability,
  }))
);
const ProductUnavailableCTA = make(
  () =>
    import('getsentry/components/productUnavailableCTA').then(module => ({
      default: module.ProductUnavailableCTA,
    })),
  NO_LOADER
);
const QuotaExceededAlert = make(
  () =>
    import('getsentry/components/performance/quotaExceededAlert').then(module => ({
      default: module.QuotaExceededAlert,
    })),
  NO_LOADER
);
const ReplaySettingsAlert = make(
  () =>
    import('./components/replaySettingsAlert').then(module => ({
      default: module.ReplaySettingsAlert,
    })),
  NO_LOADER
);
const ScmGithubMultiOrgInstall = make(() =>
  import('getsentry/overrides/scmGithubMultiOrgInstall').then(module => ({
    default: module.ScmGithubMultiOrgInstall,
  }))
);
const SeerAutomationTrial = make(
  () => import('getsentry/views/seerAutomation/trial'),
  NO_LOADER
);
const SignupForm = make(() =>
  import('getsentry/components/signupForm/signupForm').then(module => ({
    default: module.SignupForm,
  }))
);
const SpikeProtectionProjectSettings = make(
  () =>
    import('getsentry/overrides/spendVisibility/spikeProtectionProjectSettings').then(
      module => ({default: module.SpikeProtectionProjectSettings})
    ),
  NO_LOADER
);

// Only issue pages render this, and it brings the autofix section with it. The
// fallback is its own loading state.
const AiConfigureSeerQuotaSidebar = make(
  () =>
    import('getsentry/components/ai/aiConfigureSeerQuotaSidebar').then(module => ({
      default: module.AiConfigureSeerQuotaSidebar,
    })),
  <Placeholder height="160px" />
);
// Renders nothing until the billing config has loaded, with or without its chunk
const DisabledAuthProvider = make(
  () =>
    import('getsentry/components/features/disabledAuthProvider').then(module => ({
      default: module.DisabledAuthProvider,
    })),
  NO_LOADER
);
const DisabledRateLimitsAlert = make(
  () =>
    import('getsentry/components/features/disabledRateLimits').then(module => ({
      default: module.DisabledRateLimitsAlert,
    })),
  NO_LOADER
);
const DisabledCustomInboundFiltersAlert = make(
  () =>
    import('getsentry/components/features/disabledCustomInboundFilters').then(module => ({
      default: module.DisabledCustomInboundFiltersAlert,
    })),
  NO_LOADER
);
const SeerOutOfCreditsCta = make(
  () =>
    import('getsentry/components/ai/seerOutOfCreditsCta').then(module => ({
      default: module.SeerOutOfCreditsCta,
    })),
  NO_LOADER
);
const DataConsentPriorityLearnMore = make(
  () =>
    import('getsentry/components/dataConsentPriorityLearnMore').then(module => ({
      default: module.DataConsentPriorityLearnMore,
    })),
  NO_LOADER
);
const DateRangeQueryLimitFooter = make(
  () =>
    import('getsentry/components/features/dateRangeQueryLimitFooter').then(module => ({
      default: module.DateRangeQueryLimitFooter,
    })),
  NO_LOADER
);
const DisabledAlertWizard = make(
  () =>
    import('getsentry/components/features/disabledAlertWizard').then(module => ({
      default: module.DisabledAlertWizard,
    })),
  NO_LOADER
);
const DisabledDataForwarding = make(
  () =>
    import('getsentry/components/features/disabledDataForwarding').then(module => ({
      default: module.DisabledDataForwarding,
    })),
  NO_LOADER
);
// The absolute date picker only renders after the selector is opened.
const DisabledDateRange = make(
  () =>
    import('getsentry/components/features/disabledDateRange').then(module => ({
      default: module.DisabledDateRange,
    })),
  NO_LOADER
);
const DisabledDiscardGroup = make(
  () =>
    import('getsentry/components/features/disabledDiscardGroup').then(module => ({
      default: module.DisabledDiscardGroup,
    })),
  NO_LOADER
);
const PerformanceNewProjectPrompt = make(
  () =>
    import('getsentry/components/features/performanceNewProjectPrompt').then(module => ({
      default: module.PerformanceNewProjectPrompt,
    })),
  NO_LOADER
);
const ProjectPerformanceScoreCard = make(
  () =>
    import('getsentry/components/features/projectPerformanceScoreCard').then(module => ({
      default: module.ProjectPerformanceScoreCard,
    })),
  NO_LOADER
);
const DisabledCustomSymbolSources = make(
  () =>
    import('getsentry/overrides/disabledCustomSymbolSources').then(module => ({
      default: module.DisabledCustomSymbolSources,
    })),
  NO_LOADER
);
const SuperuserAccessCategory = make(
  () =>
    import('getsentry/overrides/superuserAccessCategory').then(module => ({
      default: module.SuperuserAccessCategory,
    })),
  NO_LOADER
);
// The marquee pushes the page down, so hold its place while it loads.
const SuperuserWarning = make(
  () =>
    import('getsentry/components/superuser/superuserWarning').then(module => ({
      default: module.SuperuserWarning,
    })),
  <div style={{height: SUPERUSER_MARQUEE_HEIGHT}} />
);
const GsBillingCommandPaletteActions = make(
  () =>
    import('./components/gsBillingCommandPaletteActions').then(module => ({
      default: module.GsBillingCommandPaletteActions,
    })),
  NO_LOADER
);
const ContinuousProfilingBillingRequirementBanner = make(
  () =>
    import('./components/profiling/alerts').then(module => ({
      default: module.ContinuousProfilingBillingRequirementBanner,
    })),
  NO_LOADER
);
const IntegrationFeatures = make(
  () =>
    import('getsentry/overrides/integrationFeatures').then(module => ({
      default: module.IntegrationFeatures,
    })),
  NO_LOADER
);
const IntegrationFeatureList = make(
  () =>
    import('getsentry/overrides/integrationFeatures').then(module => ({
      default: module.FeatureList,
    })),
  NO_LOADER
);
const integrationFeatureGates = {
  IntegrationFeatures,
  FeatureList: IntegrationFeatureList,
};

// Wrappers render their children untouched until the upsell chrome arrives.
// LazyLoad retries a failed fetch and keeps a failure from taking the page down.
const LazyPowerFeatureHovercard = lazy(() =>
  import('getsentry/components/powerFeatureHovercard').then(module => ({
    default: module.PowerFeatureHovercard,
  }))
);
function PowerFeatureHovercard(
  props: React.ComponentProps<typeof LazyPowerFeatureHovercard>
) {
  return (
    <LazyLoad
      LazyComponent={LazyPowerFeatureHovercard}
      loadingFallback={props.children ?? null}
      {...props}
    />
  );
}
const LazyLabelWithPowerIcon = lazy(() =>
  import('getsentry/components/labelWithPowerIcon').then(module => ({
    default: module.LabelWithPowerIcon,
  }))
);
function LabelWithPowerIcon(props: React.ComponentProps<typeof LazyLabelWithPowerIcon>) {
  // Labels without an id never get an icon
  if (props.id === undefined) {
    return props.children;
  }
  return (
    <LazyLoad
      LazyComponent={LazyLabelWithPowerIcon}
      loadingFallback={props.children ?? null}
      {...props}
    />
  );
}

const LazyTryBusinessSidebarItem = make(
  () =>
    import('getsentry/components/tryBusinessSidebarItem').then(module => ({
      default: module.TryBusinessSidebarItem,
    })),
  NO_LOADER
);
/**
 * Business plans with performance and plans that cannot self serve never see
 * the item, so they never fetch it. A `#try-business` link is the exception:
 * the item opens the upsell modal for it on every plan, shown or not.
 */
function TryBusinessSidebarItem(
  props: React.ComponentProps<typeof LazyTryBusinessSidebarItem>
) {
  const subscription = useSubscription({organization: props.organization});
  if (!subscription) {
    return null;
  }
  const isHidden =
    !subscription.canSelfServe ||
    (hasPerformance(subscription.planDetails) &&
      isBizPlanFamily(subscription.planDetails));
  if (isHidden && document.location.hash !== '#try-business') {
    return null;
  }
  return <LazyTryBusinessSidebarItem {...props} />;
}

const LazyPrimaryNavigationQuotaExceeded = make(
  () =>
    import('./components/navBillingStatus').then(module => ({
      default: module.PrimaryNavigationQuotaExceeded,
    })),
  NO_LOADER
);
/**
 * The billing status item only shows once a category has exceeded its quota.
 */
function PrimaryNavigationQuotaExceeded(
  props: React.ComponentProps<typeof LazyPrimaryNavigationQuotaExceeded>
) {
  const subscription = useSubscription();
  const hasExceededCategory =
    !!subscription?.canSelfServe &&
    Object.values(subscription.categories ?? {}).some(history => history?.usageExceeded);
  if (!hasExceededCategory) {
    return null;
  }
  return <LazyPrimaryNavigationQuotaExceeded {...props} />;
}

const GETSENTRY_OVERRIDES: Partial<Overrides> = {
  /**
   * Additional routes to be inserted into sentrys route tree
   */
  'routes:root': rootRoutes,
  'routes:stats': statsRoutes,
  'routes:org-settings': seerSettingsRoutes,
  'routes:project-settings': seerProjectSettingsRoutes,
  'routes:legacy-organization-redirects': legacyOrganizationRedirectRoutes,

  /**
   * This has more than just subscriptions...
   * and it uses it's own layout which makes it different from the other settings routes.
   */
  'routes:subscription-settings': subscriptionSettingsRoutes,

  /**
   * Analytics functionality
   */
  'analytics:raw-track-event': rawTrackAnalyticsEvent,
  'analytics:init-user': analyticsInitUser,

  /**
   * Sidebar augmentation
   */
  'sidebar:item-label': () => LabelWithPowerIcon,
  'sidebar:seer-config-reminder': props => (
    <PrimaryNavSeerConfigReminder key="seer-config-reminder" {...props} />
  ),
  'sidebar:try-business': props => (
    <TryBusinessSidebarItem key="try-business-sidebar-item" {...props} />
  ),
  'sidebar:billing-status': props => (
    <PrimaryNavigationQuotaExceeded
      key="quota-exceeded-sidebar-item"
      organization={props.organization}
    />
  ),

  /**
   * Registers usage & billing org settings as globally-available CMDK actions.
   */
  'cmdk:global-settings-actions': () => <GsBillingCommandPaletteActions />,

  /**
   * Provides billing-related items for the org settings navigation.
   */
  'react-hook:use-billing-navigation-config': useBillingNavigationConfig,

  /**
   * Drives Sentry Replay registration at the App root, so non-org routes
   * like `/onboarding/*` are covered too.
   */
  'component:replay-init': ReplayInit,
  'component:feedback-init': FeedbackInit,

  /**
   * Augment the header with the getsentry banners. This includes banners
   * and modals for various overage warnings.
   */
  'component:organization-header': () => OrganizationHeader,

  /**
   * Ensure the Invite Members button is always enabled without regard for the
   * `feature:invite-members` flag.
   */
  'member-invite-button:customization': () => InviteMembersButtonCustomization,

  /**
   * Augment the invite members modal component to start a trial before
   * inviting members.
   */
  'member-invite-modal:customization': () => MemberInviteModalCustomization,

  /**
   * Get list of organization roles
   */
  'member-invite-modal:organization-roles': getOrgRoles,

  /**
   * Ensure we enable/disable Pendo when guides change
   */
  'callback:on-guide-update': handleGuideUpdate,

  /**
   * Ensure we refresh subscription when monitors are created
   */
  'callback:on-monitor-created': handleMonitorCreated,

  /**
   * Hooks related to Spend Visibility (i.e. Per-Project Spike Protection + Spend Allocations)
   */
  'spend-visibility:spike-protection-project-settings': p => (
    <SpikeProtectionProjectSettings {...p} />
  ),

  'component:ai-configure-seer-quota-sidebar': () => AiConfigureSeerQuotaSidebar,
  'component:ai-setup-data-consent': () => AiSetupDataConsent,
  'component:seer-out-of-credits-cta': () => SeerOutOfCreditsCta,
  'component:seer-trial-cta': () => SeerAutomationTrial,
  'component:continuous-profiling-billing-requirement-banner': () =>
    ContinuousProfilingBillingRequirementBanner,
  'component:header-date-page-filter-upsell-footer': () => DateRangeQueryLimitFooter,
  /**
   * Augment the datetime picker based on plan retention days. Includes upsell interface
   */
  'component:header-date-range': () => DisabledDateRange,
  'component:header-selector-items': () => DisabledSelectorItems,
  'component:member-list-header': () => MemberListHeader,
  'component:disabled-member': () => DisabledMemberView,
  'component:disabled-member-tooltip': () => DisabledMemberTooltip,
  'component:disabled-custom-symbol-sources': () => DisabledCustomSymbolSources,
  'component:org-stats-banner': () => OrgStatsBanner,
  'component:org-stats-profiling-banner': () => OrgStatsProfilingBanner,
  'component:enhanced-org-stats': () => EnhancedOrganizationStats,
  'component:explore-quota-exceeded-alert': () => QuotaExceededAlert,
  'component:first-party-integration-alert': () => FirstPartyIntegrationAlertHook,
  'component:first-party-integration-additional-cta': () =>
    FirstPartyIntegrationAdditionalCTA,
  'component:scm-github-multi-org-install': () => ScmGithubMultiOrgInstall,
  'component:replay-settings-alert': () => ReplaySettingsAlert,
  'component:product-unavailable-cta': () => ProductUnavailableCTA,
  'component:product-selection-availability': () => ProductSelectionAvailability,
  'component:superuser-access-category': SuperuserAccessCategory,
  'component:superuser-warning': p => <SuperuserWarning {...p} />,
  'component:superuser-warning-excluded': shouldExcludeOrg,
  'component:crons-list-page-header': () => CronsBillingBanner,
  'react-hook:route-activated': useRouteActivatedHook,
  'react-hook:use-button-tracking': useButtonTracking,
  'react-hook:use-default-max-pickable-days': useDefaultMaxPickableDays,
  'react-hook:use-max-pickable-days': useMaxPickableDays,
  'react-hook:use-get-max-retention-days': useGetMaxRetentionDays,
  'react-hook:use-metric-detector-limit': useMetricDetectorLimit,
  'react-hook:use-dashboard-dataset-retention-limit': useDashboardDatasetRetentionLimit,
  'react-hook:use-experiment': useExperiment,
  'react-hook:use-replay-for-critical-flow': useReplayForCriticalFlow,
  'react-hook:use-scm-feature-meta': useScmFeatureMeta,
  'component:partnership-agreement': p => (
    <LazyLoad LazyComponent={PartnershipAgreement} {...p} />
  ),
  'component:dashboards-limit-provider': () => DashboardsLimitProvider,
  'component:signup-form': () => SignupForm,
  'component:data-consent-banner': () => DataConsentBanner,
  'component:data-consent-priority-learn-more': () => DataConsentPriorityLearnMore,
  'component:organization-membership-settings': () => OrganizationMembershipSettingsForm,
  'component:metric-alert-quota-message': MetricAlertQuotaMessage,
  'component:metric-alert-quota-icon': MetricAlertQuotaIcon,

  /**
   * Augment disable feature hooks for augmenting with upsell interfaces
   */

  'feature-disabled:discard-groups': p => <DisabledDiscardGroup {...p} />,
  'feature-disabled:data-forwarding': p => <DisabledDataForwarding {...p} />,
  'feature-disabled:rate-limits': p =>
    typeof p.children === 'function'
      ? p.children({
          ...p,
          renderDisabled: props => <DisabledRateLimitsAlert {...props} />,
        })
      : p.children,
  'feature-disabled:sso-basic': p => <DisabledAuthProvider {...p} />,
  'feature-disabled:sso-saml2': p => <DisabledAuthProvider {...p} />,
  'feature-disabled:custom-inbound-filters': p =>
    typeof p.children === 'function'
      ? p.children({
          ...p,
          renderDisabled: props => <DisabledCustomInboundFiltersAlert {...props} />,
        })
      : p.children,
  'feature-disabled:discover2-sidebar-item': p =>
    typeof p.children === 'function' ? p.children(p) : p.children,
  'feature-disabled:performance-new-project': p => (
    <PerformanceNewProjectPrompt {...p}>
      {typeof p.children === 'function' ? p.children(p) : p.children}
    </PerformanceNewProjectPrompt>
  ),
  'feature-disabled:discover2-page': p => (
    <LazyLoad LazyComponent={DisabledDiscover2Page} {...p}>
      {typeof p.children === 'function' ? p.children(p) : p.children}
    </LazyLoad>
  ),
  'feature-disabled:alerts-page': p => (
    <LazyLoad
      LazyComponent={DisabledAlertsPage}
      organization={p.organization}
      features={p.features}
    />
  ),
  'feature-disabled:alert-wizard-performance': p => (
    <DisabledAlertWizard {...p}>
      {typeof p.children === 'function' ? p.children(p) : p.children}
    </DisabledAlertWizard>
  ),
  'feature-disabled:project-performance-score-card': p => (
    <ProjectPerformanceScoreCard {...p}>
      {typeof p.children === 'function' ? p.children(p) : p.children}
    </ProjectPerformanceScoreCard>
  ),
  'feature-disabled:open-discover': p => (
    <PowerFeatureHovercard features={['organizations:discover-basic']} id="open-discover">
      {typeof p.children === 'function' ? p.children(p) : p.children}
    </PowerFeatureHovercard>
  ),
  'feature-disabled:grid-editable-actions': p => (
    <PowerFeatureHovercard
      features={['organizations:discover-query']}
      id="discover-query"
    >
      {typeof p.children === 'function' ? p.children(p) : p.children}
    </PowerFeatureHovercard>
  ),
  'feature-disabled:discover-saved-query-create': p => (
    <PowerFeatureHovercard
      features={['organizations:discover-query']}
      id="discover-saved-query"
    >
      {typeof p.children === 'function' ? p.children(p) : p.children}
    </PowerFeatureHovercard>
  ),
  'feature-disabled:issue-views': p => (
    <PowerFeatureHovercard
      features={['organizations:issue-views']}
      id="issue-views"
      useLearnMoreLink
    >
      {typeof p.children === 'function' ? p.children(p) : p.children}
    </PowerFeatureHovercard>
  ),

  /**
   * Augment integration installation modals with feature grouping based on
   * plan availability
   */
  'integrations:feature-gates': () => integrationFeatureGates,
};

// NOTE(ts): We modify the signature of Object.entries here so that we can
// obtain the proper type tuples while iterating our hooks list.
const entries = Object.entries as <T>(
  o: T
) => Array<[Extract<keyof T, string>, T[keyof T]]>;

export const registerGsAppOverrides = () =>
  entries(GETSENTRY_OVERRIDES).forEach(entry => registerOverride(...entry));
