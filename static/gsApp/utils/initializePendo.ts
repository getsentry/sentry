import type {Client} from 'sentry/api';
import {ConfigStore} from 'sentry/stores/configStore';
import {GuideStore} from 'sentry/stores/guideStore';
import type {Organization} from 'sentry/types/organization';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';

import type {Subscription} from 'getsentry/types';
import {getPendoAccountFields} from 'getsentry/utils/pendo';

export async function initializePendo(
  api: Client,
  organization: Organization,
  subscription: Subscription
): Promise<void> {
  if (!window.pendo || typeof window.pendo.initialize !== 'function') {
    return;
  }
  try {
    const data = await api.requestPromise(
      getApiUrl('/organizations/$organizationIdOrSlug/pendo-details/', {
        path: {organizationIdOrSlug: organization.slug},
      })
    );

    const user = ConfigStore.get('user');
    // if there is a current guide active, delay Pendo until it's done
    // if no current active guide, can just start Pendo
    // TODO: should delay Pendo if there is any popup at all that's blocking and not just guides
    const guideIsActive = !!GuideStore.getState().currentGuide;
    window.pendo.initialize({
      guides: {delay: guideIsActive},
      visitor: {
        id: `${organization.id}.${user.id}`, // need uniqueness per org per user
        userId: user.id,
        role: organization.orgRole,
        isDarkMode: ConfigStore.get('theme') === 'dark',
        ...data.userDetails,
      },

      account: {
        id: organization.id,
        ...getPendoAccountFields(subscription, organization),
        ...data.organizationDetails,
      },
    });
  } catch (err) {
    // server will catch any 500 errors that need attention
    return;
  }
}
