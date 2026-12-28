import {Outlet} from 'react-router';
import {useProfiler} from '@sentry/react';
import {useStore} from 'zustand';
import {useShallow} from 'zustand/react/shallow';

import {Container} from '@sentry/scraps/layout';

import {NotFound} from 'sentry/components/errors/notFound';
import {InitialLoadingIndicator} from 'sentry/components/initialLoadingIndicator';
import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {
  ORGANIZATION_FETCH_ERROR_TYPES,
  OrganizationStore,
} from 'sentry/stores/organizationStore';

function OrganizationLoadingIndicator() {
  /* Track how long this component is rendered for. */
  useProfiler('OrganizationLoadingIndicator', {hasRenderSpan: true});

  return <InitialLoadingIndicator fallback={<LoadingIndicator />} />;
}

interface Props {
  children: React.JSX.Element;
}

/**
 * Ensures the current organization is loaded. A loading indicator will be
 * rendered while loading the organization.
 */
export function OrganizationContainer({children}: Props) {
  const {loading, error, errorType} = useStore(
    OrganizationStore,
    useShallow(state => ({
      loading: state.loading,
      error: state.error,
      errorType: state.errorType,
    }))
  );

  if (loading) {
    return <OrganizationLoadingIndicator />;
  }

  // XXX(epurkhiser): There is a special case scenarion when we're unable to
  // load an organization due to access issues. Right now this is VERY SPECIFIC
  // to being able to enable 2FA, or a user not being a member of any org.
  //
  // In this scenario we render the children **explicitly without an
  // organization in context**.
  //
  // TODO(epurkhiser): This scenario desprately should be improved
  if (
    error &&
    (errorType === ORGANIZATION_FETCH_ERROR_TYPES.ORG_NO_ACCESS ||
      errorType === ORGANIZATION_FETCH_ERROR_TYPES.NO_ORGS)
  ) {
    return children;
  }

  if (error) {
    return (
      <Container padding="2xl">
        {errorType === ORGANIZATION_FETCH_ERROR_TYPES.ORG_NOT_FOUND ? (
          <NotFound />
        ) : (
          <LoadingError />
        )}
      </Container>
    );
  }

  return children;
}

/**
 * Route component version of OrganizationContainer that uses <Outlet />.
 */
export function OrganizationContainerRoute() {
  return (
    <OrganizationContainer>
      <Outlet />
    </OrganizationContainer>
  );
}
