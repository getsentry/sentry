import {Fragment, useEffect, useRef} from 'react';
import {css, Global} from '@emotion/react';
import * as Sentry from '@sentry/react';

import type {Client} from 'sentry/api';
import {makeLazyloadComponent} from 'sentry/makeLazyloadComponent';
import type {Organization} from 'sentry/types/organization';
import {useApi} from 'sentry/utils/useApi';

import {useSubscription} from 'getsentry/hooks/useSubscription';
import type {Subscription} from 'getsentry/types';
import {isTrial} from 'getsentry/utils/subscriptionChecks';
import {useSeerAutoReloadModalLink} from 'getsentry/views/subscriptionPage/seerWallet/useSeerAutoReloadModalLink';

/**
 * Pendo gives embedded guides a fixed pixel height when they render and only
 * re-measures overlay guides on window resize. The content area can narrow
 * without a window resize (e.g. when the Seer sidebar is expanded), so wrapped
 * text in embedded guides would overflow their container. Overlay guides are
 * mounted on <body>, so scoping to #main only affects embedded guides.
 */
const pendoEmbeddedGuideStyles = css`
  #main [id^='pendo-g-'] {
    height: auto !important;
  }
`;

interface Props {
  organization: Organization;
}

/**
 * Reads the location on its own, so a location change re-renders only this
 * and not the banners next to it.
 */
function SeerAutoReloadModalLink({organization}: Props) {
  useSeerAutoReloadModalLink(organization);
  return null;
}

const GSBanner = makeLazyloadComponent(
  () =>
    import('getsentry/components/gsBanner').then(module => ({default: module.GSBanner})),
  null
);

/**
 * Whether GSBanner could have a banner or modal to show. It renders nothing
 * for every other subscription, which then never has to fetch it.
 */
function mayHaveBanner(subscription: Subscription, organization: Organization) {
  return (
    subscription.isPastDue ||
    subscription.isSuspended ||
    isTrial(subscription) ||
    (subscription.productTrials?.length ?? 0) > 0 ||
    (subscription.membersDeactivatedFromLimit > 0 &&
      organization.access.includes('org:billing'))
  );
}

function startPendo(api: Client, organization: Organization, subscription: Subscription) {
  import('getsentry/utils/initializePendo')
    .then(({initializePendo}) => initializePendo(api, organization, subscription))
    .catch(Sentry.captureException);
}

function Banners({organization}: Props) {
  const api = useApi();
  const subscription = useSubscription({organization});
  const pendoStarted = useRef(false);

  useEffect(() => {
    // Pendo is initialized once, with the subscription that loaded first
    if (
      pendoStarted.current ||
      !subscription ||
      typeof window.pendo?.initialize !== 'function'
    ) {
      return;
    }
    pendoStarted.current = true;
    startPendo(api, organization, subscription);
  }, [api, organization, subscription]);

  if (!subscription || !mayHaveBanner(subscription, organization)) {
    return null;
  }

  return <GSBanner organization={organization} />;
}

export function OrganizationHeader({organization}: Props) {
  return (
    <Fragment>
      <SeerAutoReloadModalLink organization={organization} />
      <Global styles={pendoEmbeddedGuideStyles} />
      <Banners organization={organization} />
    </Fragment>
  );
}
