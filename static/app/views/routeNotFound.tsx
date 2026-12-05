import {useLayoutEffect} from 'react';
import * as Sentry from '@sentry/react';

import {Stack} from '@sentry/scraps/layout';

import {NotFound} from 'sentry/components/errors/notFound';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {t} from 'sentry/locale';
import {useLocation} from 'sentry/utils/useLocation';
import {useNavigate} from 'sentry/utils/useNavigate';

import {useLastKnownRoute} from './lastKnownRouteContextProvider';

export function RouteNotFound() {
  const navigate = useNavigate();
  const {pathname, search, hash} = useLocation();
  const lastKnownRoute = useLastKnownRoute();
  const isMissingSlash = pathname[pathname.length - 1] !== '/';
  // A path starting with `//` is treated as a protocol-relative (external) URL
  // by the router, so collapse repeated leading slashes before redirecting.
  const hasDuplicateLeadingSlash = pathname.startsWith('//');
  const shouldRedirect = isMissingSlash || hasDuplicateLeadingSlash;

  useLayoutEffect(() => {
    // Attempt to fix leading/trailing slashes first
    if (shouldRedirect) {
      const fixedPathname = pathname.replace(/^\/+/, '/');
      const withTrailingSlash = fixedPathname.endsWith('/')
        ? fixedPathname
        : `${fixedPathname}/`;
      navigate(`${withTrailingSlash}${search}${hash}`, {replace: true});
      return;
    }

    Sentry.withScope(scope => {
      scope.setFingerprint(['RouteNotFound']);
      scope.setTag('isMissingSlash', isMissingSlash);
      scope.setTag('pathname', pathname);
      scope.setTag('lastKnownRoute', lastKnownRoute);
      Sentry.captureException(new Error('Route not found'));
    });
  }, [pathname, search, hash, isMissingSlash, shouldRedirect, lastKnownRoute, navigate]);

  if (shouldRedirect) {
    return null;
  }

  return (
    <SentryDocumentTitle title={t('Page Not Found')}>
      <Stack flex={1} padding="2xl 3xl">
        <NotFound />
      </Stack>
    </SentryDocumentTitle>
  );
}
