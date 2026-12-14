import {createContext, useContext, useLayoutEffect} from 'react';

interface AuthLayoutOptions {
  topPadding?: string;
}

export const AuthLayoutContext = createContext<
  ((topPadding: AuthLayoutOptions['topPadding']) => void) | null
>(null);

/** @tmpUnused */
export function useAuthLayout({topPadding}: AuthLayoutOptions) {
  const setTopPadding = useContext(AuthLayoutContext);

  useLayoutEffect(() => {
    if (!setTopPadding || topPadding === undefined) {
      return;
    }

    setTopPadding(topPadding);
    return () => setTopPadding(undefined);
  }, [setTopPadding, topPadding]);
}
