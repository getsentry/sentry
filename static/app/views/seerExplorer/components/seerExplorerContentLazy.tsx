import {lazy, Suspense} from 'react';

import {Flex} from '@sentry/scraps/layout';

import {LoadingIndicator} from 'sentry/components/loadingIndicator';

import type {SeerExplorerContent as SeerExplorerContentComponent} from './seerExplorerContent';

const LazySeerExplorerContent = lazy(() =>
  import('./seerExplorerContent').then(m => ({default: m.SeerExplorerContent}))
);

/**
 * The explorer chat UI only renders once the explorer is open, so its code
 * stays out of the app shell. Errors are left to the surface's own boundary.
 */
export function SeerExplorerContent(
  props: React.ComponentProps<typeof SeerExplorerContentComponent>
) {
  return (
    <Suspense
      fallback={
        <Flex flex="1" align="center" justify="center" height="100%">
          <LoadingIndicator />
        </Flex>
      }
    >
      <LazySeerExplorerContent {...props} />
    </Suspense>
  );
}
