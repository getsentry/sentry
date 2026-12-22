import {useEffect, useState, type ReactNode} from 'react';

/** Holds back a loading state so fast responses don't flash it. */
export function DelayedLoading({children}: {children: ReactNode}) {
  const [visible, setVisible] = useState(false);
  useEffect(() => {
    const timer = window.setTimeout(() => setVisible(true), 300);
    return () => window.clearTimeout(timer);
  }, []);

  return visible ? children : null;
}
