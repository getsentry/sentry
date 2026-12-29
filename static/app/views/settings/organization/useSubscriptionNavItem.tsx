import {getOverride} from 'sentry/overrideRegistry';
import {ConfigStore} from 'sentry/stores/configStore';
import {replaceRouterParams} from 'sentry/utils/replaceRouterParams';
import {useOrganization} from 'sentry/utils/useOrganization';
import {isItemVisible} from 'sentry/views/settings/components/settingsNavigationGroup';

/**
 * The settings nav's Subscription item, or null when the settings nav hides it
 * from the current user or the override is not registered (self-hosted).
 */
export function useSubscriptionNavItem(): {title: string; to: string} | null {
  const organization = useOrganization();
  const useBillingNavConfig =
    getOverride('react-hook:use-billing-navigation-config') ?? (() => null);
  const billingNavConfig = useBillingNavConfig(); // oxlint-disable-line react/hooks -- Hook comes from the override registry, which is populated before React renders.

  const item = billingNavConfig?.items.find(navItem => navItem.id === 'subscription');
  if (!billingNavConfig || !item) {
    return null;
  }

  const isVisible = isItemVisible(item, {
    ...billingNavConfig,
    access: new Set(organization.access),
    features: new Set(organization.features),
    organization,
    isSelfHosted: ConfigStore.get('isSelfHosted'),
  });
  if (!isVisible) {
    return null;
  }

  return {
    title: item.title,
    to: replaceRouterParams(item.path, {orgId: organization.slug}),
  };
}
