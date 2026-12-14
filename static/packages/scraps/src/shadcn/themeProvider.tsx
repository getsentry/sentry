import {
  createContext,
  useCallback,
  useContext,
  useLayoutEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react';

import {ScrapsProvider} from '@sentry/scraps/provider';
import {useMedia} from '@sentry/scraps/useMedia';

type Theme = 'dark' | 'light' | 'system';

interface ThemeProviderProps {
  children: ReactNode;
  defaultTheme?: Theme;
  storageKey?: string;
}

interface ThemeProviderState {
  setTheme: (theme: Theme) => void;
  theme: Theme;
}

const ThemeProviderContext = createContext<ThemeProviderState>({
  theme: 'system',
  setTheme: () => {},
});

/**
 * Replaces the shadcn/ui Vite `ThemeProvider` with the same API. Scraps colors
 * follow `data-color-scheme`, which `ScrapsProvider` writes, while Tailwind's
 * `dark:` variant follows the `.dark` class, so this keeps both on `<html>`.
 */
export function ThemeProvider({
  children,
  defaultTheme = 'system',
  storageKey = 'vite-ui-theme',
}: ThemeProviderProps) {
  const [theme, setStoredTheme] = useState<Theme>(
    () => (localStorage.getItem(storageKey) as Theme | null) ?? defaultTheme
  );
  const prefersDark = useMedia('(prefers-color-scheme: dark)');
  const resolved = theme === 'system' ? (prefersDark ? 'dark' : 'light') : theme;

  useLayoutEffect(() => {
    const root = document.documentElement;
    root.classList.remove('light', 'dark');
    root.classList.add(resolved);
  }, [resolved]);

  const setTheme = useCallback(
    (next: Theme) => {
      localStorage.setItem(storageKey, next);
      setStoredTheme(next);
    },
    [storageKey]
  );
  const value = useMemo(() => ({theme, setTheme}), [theme, setTheme]);

  return (
    <ThemeProviderContext value={value}>
      <ScrapsProvider colorScheme={theme}>{children}</ScrapsProvider>
    </ThemeProviderContext>
  );
}

export function useTheme() {
  return useContext(ThemeProviderContext);
}
