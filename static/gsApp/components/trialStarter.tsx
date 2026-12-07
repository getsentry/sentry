import {useState} from 'react';

import {fetchOrganizationDetails} from 'sentry/actionCreators/organization';
import type {Organization} from 'sentry/types/organization';
import {useApi} from 'sentry/utils/useApi';

import {SubscriptionLoadingFallback} from 'getsentry/components/subscriptionLoadingFallback';
import {useSubscription} from 'getsentry/hooks/useSubscription';
import {SubscriptionStore} from 'getsentry/stores/subscriptionStore';
import type {Subscription} from 'getsentry/types';
import {trackMarketingEvent} from 'getsentry/utils/trackMarketingEvent';

type ChildProps = {
  startTrial: () => Promise<void>;
  subscription: Subscription;
  trialFailed: boolean;
  trialStarted: boolean;
  trialStarting: boolean;
};
type Props = {
  children: (args: ChildProps) => React.ReactNode;
  organization: Organization;
  source: string;
  onTrialFailed?: (err: Error) => void;
  onTrialStarted?: () => void;
  requestData?: Record<string, unknown>;
};

function TrialStarter(props: Props) {
  // Starting a trial can unmount this component, which would cancel the organization reload.
  const api = useApi({persistInFlight: true});
  const [trialStarting, setTrialStarting] = useState(false);
  const [trialStarted, setTrialStarted] = useState(false);
  const [trialFailed, setTrialFailed] = useState(false);
  const subscription = useSubscription({organization: props.organization});

  const handleStartTrial = async () => {
    const {organization, source, requestData} = props;
    setTrialStarting(true);
    let data: any;
    let url: any;
    if (requestData) {
      data = {referrer: source, ...requestData};
      url = `/customers/${organization.slug}/product-trial/`;
    } else {
      data = {trial: true, referrer: source};
      url = `/customers/${organization.slug}/`;
    }

    try {
      await api.requestPromise(url, {method: 'PUT', data});
    } catch (err) {
      props.onTrialFailed?.(err as Error);
      setTrialStarting(false);
      setTrialFailed(true);
      return;
    }

    setTrialStarting(false);
    setTrialStarted(true);
    trackMarketingEvent('Start Trial');
    props.onTrialStarted?.();

    // Refresh organization and subscription state
    SubscriptionStore.loadData(organization.slug, null, {markStartedTrial: true});
    fetchOrganizationDetails(api, organization.slug);

    // we showed the "new" icon for the upsell that wasn't the actual dashboard
    // we should clear this so folks can see "new" for the actual dashboard
    localStorage.removeItem('sidebar-new-seen:customizable-dashboards');
  };

  if (!subscription) {
    return <SubscriptionLoadingFallback organization={props.organization} />;
  }

  return props.children({
    startTrial: handleStartTrial,
    trialStarting,
    trialStarted,
    trialFailed,
    subscription,
  });
}

export {TrialStarter};
