import {useEffect} from 'react';

import {Container} from '@sentry/scraps/layout';
import type {ContainerProps} from '@sentry/scraps/layout';

import {getSdkReplay, useReplayReady} from 'getsentry/utils/useReplayInit';

export function SubscriptionPageContainer({
  children,
  ...rest
}: {children: React.ReactNode} & Omit<ContainerProps, 'children'>) {
  // Replay registers once the browser is idle, which can be after this mounts
  const replayReady = useReplayReady();

  useEffect(() => {
    if (replayReady) {
      getSdkReplay()?.start();
    }
  }, [replayReady]);

  return (
    <Container background="primary" flexGrow={1} padding="xl" {...rest}>
      {children}
    </Container>
  );
}
