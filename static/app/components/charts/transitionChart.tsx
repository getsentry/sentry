import {Fragment, useState} from 'react';

import {LoadingPanel} from './loadingPanel';

type Props = {
  loading: boolean;
  reloading: boolean;
  children?: React.ReactNode;
  height?: string;
};

export function TransitionChart({loading, reloading, height, children}: Props) {
  const [wasReloading, setWasReloading] = useState(reloading);
  const [finishedReloads, setFinishedReloads] = useState(0);

  if (wasReloading !== reloading) {
    setWasReloading(reloading);
    if (!reloading) {
      setFinishedReloads(finishedReloads + 1);
    }
  }

  if (loading && !reloading) {
    return <LoadingPanel height={height} data-test-id="events-request-loading" />;
  }

  return <Fragment key={`${loading}-${finishedReloads}`}>{children}</Fragment>;
}
