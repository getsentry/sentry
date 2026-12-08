import {matchPath} from 'react-router';

import {useLocation} from 'sentry/utils/useLocation';
import {useOrganization} from 'sentry/utils/useOrganization';

export function useSettingsNavigation(): boolean {
  const organization = useOrganization({allowNull: true});
  const {pathname} = useLocation();

  // Without an organization, account settings keep the app navigation.
  return !!organization && !!matchPath({path: '/settings', end: false}, pathname);
}
