import {lazy, Suspense, useEffect, useState} from 'react';
import {createBrowserRouter} from 'react-router';
import {RouterProvider} from 'react-router/dom';
import {wrapCreateBrowserRouter} from '@sentry/react';
import {MotionConfig} from 'framer-motion';

import {CommandPaletteProvider} from './components/commandPalette/ui/cmdk';
import {FrontendVersionProvider} from './components/frontendVersionContext';
import {DocumentTitleManager} from './components/sentryDocumentTitle/documentTitleManager';
import {ThemeAndStyleProvider} from './components/themeAndStyleProvider';
import {SENTRY_RELEASE_VERSION} from './constants/sdk';
import {NuqsAdapter} from './router/nuqsAdapter';
import {preload} from './router/preload';
import {RouteConfigProvider} from './router/routeConfigContext';
import {createPatchRoutesOnNavigation} from './router/routeSections';
import {buildShellRoutes} from './router/shellRoutes';
import {ServiceWorkerProvider} from './serviceWorker/client/serviceWorkerContext';
import {useColorscheme} from './utils/useColorscheme';
import {setApiNavigate} from './api';
import {AppQueryClientProvider} from './appQueryClient';
import {USE_TANSTACK_DEVTOOL} from './constants';

// Keep the production check at the import site so DefinePlugin can remove the
// dynamic import from Rspack's production module graph.
const SentryTanStackDevtools =
  process.env.NODE_ENV !== 'production' && USE_TANSTACK_DEVTOOL
    ? lazy(() =>
        import('sentry/components/tanstackDevtools').then(module => ({
          default: module.SentryTanStackDevtools,
        }))
      )
    : null;

function buildRouter() {
  const sentryCreateBrowserRouter = wrapCreateBrowserRouter(createBrowserRouter);
  // Only the shell routes are known up front. The route section for a URL is
  // fetched and mounted by patchRoutesOnNavigation before the navigation to it
  // completes.
  const router = sentryCreateBrowserRouter(buildShellRoutes(), {
    patchRoutesOnNavigation: createPatchRoutesOnNavigation(pathname =>
      router.match(pathname)
    ),
  });
  setApiNavigate(router.navigate.bind(router));

  return router;
}

export function Main() {
  const [router] = useState(buildRouter);
  useColorscheme();

  useEffect(() => {
    preload(router.routes, window.location.pathname);
  }, [router.routes]);

  return (
    <MotionConfig reducedMotion="user">
      <AppQueryClientProvider>
        <DocumentTitleManager>
          <FrontendVersionProvider releaseVersion={SENTRY_RELEASE_VERSION ?? null}>
            <ServiceWorkerProvider>
              <ThemeAndStyleProvider>
                <NuqsAdapter defaultOptions={{shallow: false}}>
                  <CommandPaletteProvider>
                    <RouteConfigProvider value={router.routes}>
                      <RouterProvider router={router} useTransitions={false} />
                    </RouteConfigProvider>
                  </CommandPaletteProvider>
                </NuqsAdapter>
                {SentryTanStackDevtools ? (
                  <Suspense fallback={null}>
                    <SentryTanStackDevtools />
                  </Suspense>
                ) : null}
              </ThemeAndStyleProvider>
            </ServiceWorkerProvider>
          </FrontendVersionProvider>
        </DocumentTitleManager>
      </AppQueryClientProvider>
    </MotionConfig>
  );
}
