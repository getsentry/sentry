import {useLayoutEffect} from 'react';
import {useLocation, useNavigate} from 'react-router';
import * as Sentry from '@sentry/react';

import {Stack} from '@sentry/scraps/layout';

import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {t} from 'sentry/locale';

import {useLastKnownRoute} from './lastKnownRouteContextProvider';
import {NotFoundPage} from './notFoundPage';

export function RouteNotFound() {
  const navigate = useNavigate();
  const location = useLocation();
  const lastKnownRoute = useLastKnownRoute();
  const isMissingSlash = !location.pathname.endsWith('/');

  useLayoutEffect(() => {
    // Attempt to fix trailing slashes first
    if (isMissingSlash) {
      navigate({...location, pathname: `${location.pathname}/`}, {replace: true});
      return;
    }

    Sentry.withScope(scope => {
      scope.setFingerprint(['RouteNotFound']);
      scope.setTag('isMissingSlash', isMissingSlash);
      scope.setTag('pathname', location.pathname);
      scope.setTag('lastKnownRoute', lastKnownRoute);
      Sentry.captureException(new Error('Route not found'));
    });
  }, [location, isMissingSlash, lastKnownRoute, navigate]);

  if (isMissingSlash) {
    return null;
  }

  return (
    <SentryDocumentTitle title={t('Page Not Found')}>
      <Stack flex={1} padding="2xl 3xl">
        <NotFoundPage title={t('Page Not Found')} />
      </Stack>
    </SentryDocumentTitle>
  );
}
