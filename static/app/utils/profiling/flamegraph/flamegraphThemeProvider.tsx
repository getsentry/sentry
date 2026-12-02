import {createContext, useCallback, useMemo, useState} from 'react';
import cloneDeep from 'lodash/cloneDeep';
import {useStore} from 'zustand';

import {useResolvedTheme} from '@sentry/scraps/theme';

import {ConfigStore} from 'sentry/stores/configStore';

import type {FlamegraphTheme} from './flamegraphTheme';
import {makeDarkFlamegraphTheme, makeLightFlamegraphTheme} from './flamegraphTheme';

export const FlamegraphThemeContext = createContext<FlamegraphTheme | null>(null);

type FlamegraphThemeMutationCallback = (
  theme: FlamegraphTheme,
  colorMode?: 'light' | 'dark'
) => FlamegraphTheme;

const FlamegraphThemeMutationContext = createContext<
  ((cb: FlamegraphThemeMutationCallback) => void) | null
>(null);

interface FlamegraphThemeProviderProps {
  children: React.ReactNode;
}

function FlamegraphThemeProvider(
  props: FlamegraphThemeProviderProps
): React.ReactElement {
  const theme = useResolvedTheme();
  const colorMode = useStore(ConfigStore, state => state.theme);
  const [mutation, setMutation] = useState<FlamegraphThemeMutationCallback | null>(null);

  const addModifier = useCallback((cb: FlamegraphThemeMutationCallback) => {
    setMutation(() => cb);
  }, []);

  const activeFlamegraphTheme = useMemo(() => {
    const flamegraphTheme =
      colorMode === 'light'
        ? makeLightFlamegraphTheme(theme)
        : makeDarkFlamegraphTheme(theme);

    if (!mutation) {
      return flamegraphTheme;
    }
    const clonedTheme = cloneDeep(flamegraphTheme);
    return mutation(clonedTheme, colorMode);
  }, [mutation, colorMode, theme]);

  return (
    <FlamegraphThemeMutationContext value={addModifier}>
      <FlamegraphThemeContext value={activeFlamegraphTheme}>
        {props.children}
      </FlamegraphThemeContext>
    </FlamegraphThemeMutationContext>
  );
}

export {FlamegraphThemeProvider};
