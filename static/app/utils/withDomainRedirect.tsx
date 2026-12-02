import {generatePath, Navigate, useLocation} from 'react-router';
import trimEnd from 'lodash/trimEnd';
import trimStart from 'lodash/trimStart';

import {useMatchedRoute} from 'sentry/router/useMatchedRoute';
import {ConfigStore} from 'sentry/stores/configStore';

import {normalizeUrl} from './url/normalizeUrl';
import {testableWindowLocation} from './testableWindowLocation';
import {useOrganization} from './useOrganization';

/**
 * On a customer domain, redirects organization-prefixed routes to their shorter
 * form, such as `/organizations/:orgId/issues/` to `/issues/`.
 * Same-domain redirects replace the history entry.
 * When the current organization and subdomain are both known, a slug mismatch
 * or disabled multi-region support triggers a full reload through the main
 * Sentry URL so the server can choose the destination.
 */
export function withDomainRedirect(WrappedComponent: React.ComponentType<any>) {
  // eslint-disable-next-line @typescript-eslint/no-restricted-types
  return function WithDomainRedirectWrapper(props: object) {
    const {customerDomain, links, features} = ConfigStore.getState();
    const {sentryUrl} = links;
    const currentOrganization = useOrganization({allowNull: true});
    const {pattern, params} = useMatchedRoute();
    const {search, hash} = useLocation();

    if (!customerDomain) {
      return <WrappedComponent {...props} />;
    }

    if (
      currentOrganization &&
      customerDomain.subdomain &&
      (currentOrganization.slug !== customerDomain.subdomain ||
        !features.has('system:multi-region'))
    ) {
      const redirectPath = `${window.location.pathname}${window.location.search}${window.location.hash}`;
      const serverRedirectUrl = `${trimEnd(sentryUrl, '/')}/${trimStart(redirectPath, '/')}`;
      testableWindowLocation.replace(serverRedirectUrl);
      return null;
    }

    const orglessPattern = normalizeUrl(pattern, {forceCustomerDomain: true});
    if (orglessPattern === pattern) {
      return <WrappedComponent {...props} />;
    }

    const pathname = `${trimEnd(generatePath(orglessPattern, params), '/')}/`;
    return <Navigate to={{pathname, search, hash}} replace />;
  };
}
