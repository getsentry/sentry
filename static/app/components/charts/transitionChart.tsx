import {Fragment, useState} from 'react';

import {LoadingPanel} from './loadingPanel';

type Props = {
  loading: boolean;
  reloading: boolean;
  children?: React.ReactNode;
  height?: string;
};

export function TransitionChart({loading, reloading, height = '200px', children}: Props) {
  // Transitions are controlled using variables called:
  // - loading and,
  // - reloading (also called pending in other apps)
  //
  // This component remounts the chart to ensure the stable transition
  // from one dataset to the next.
  const [previous, setPrevious] = useState({loading, reloading, key: 1});

  let key = previous.key;
  if (previous.loading !== loading || previous.reloading !== reloading) {
    // Remount the children whenever loading changes, regardless of reloading,
    // and whenever the chart goes from reloading (pending) to a non-loading
    // state. Do not remount when going from loaded to pending, or while loading.
    const shouldRemount =
      previous.loading !== loading || (!loading && previous.reloading && !reloading);

    if (shouldRemount) {
      key += 1;
    }

    setPrevious({loading, reloading, key});
  }

  if (loading && !reloading) {
    return <LoadingPanel height={height} data-test-id="events-request-loading" />;
  }

  // We make use of the key prop to explicitly remount the children
  // https://react.dev/learn/preserving-and-resetting-state#option-2-resetting-state-with-a-key
  return <Fragment key={String(key)}>{children}</Fragment>;
}
