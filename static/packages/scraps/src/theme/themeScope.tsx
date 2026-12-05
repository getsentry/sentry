import {createContext, useContext, useLayoutEffect, useMemo, type ReactNode} from 'react';
import {ThemeProvider} from '@emotion/react';

import {useMedia} from '@sentry/scraps/useMedia';

import {darkVariableTheme, lightVariableTheme, type SentryTheme} from './theme';

export type ColorScheme = 'light' | 'dark' | 'system';
export type LightThemeName = 'default';
export type DarkThemeName = 'default' | NonNullable<SentryTheme['themeDark']>;

export interface ThemeScopeProps {
  children: ReactNode;
  /**
   * Inherited from the nearest parent scope when unset. The root defaults to
   * `system`, which follows the operating system.
   */
  colorScheme?: ColorScheme;
  /**
   * Dark theme variant. Inherited from the nearest parent scope when unset.
   */
  dark?: DarkThemeName;
  /**
   * Light theme variant. Inherited from the nearest parent scope when unset.
   */
  light?: LightThemeName;
}

interface Scope {
  colorScheme: ColorScheme;
  dark: DarkThemeName;
  light: LightThemeName;
}

interface ScopeContextValue extends Scope {
  /**
   * False for the root scope, whose attributes are on `<html>` and so
   * already apply to content portaled into `document.body`.
   */
  hasElement: boolean;
}

const ThemeScopeContext = createContext<ScopeContextValue | null>(null);

function useScope({colorScheme, dark, light}: Omit<ThemeScopeProps, 'children'>): Scope {
  const parent = useContext(ThemeScopeContext);
  return {
    colorScheme: colorScheme ?? parent?.colorScheme ?? 'system',
    dark: dark ?? parent?.dark ?? 'default',
    light: light ?? parent?.light ?? 'default',
  };
}

function useScopeTheme({colorScheme, dark}: Scope): SentryTheme {
  const prefersDark = useMedia('(prefers-color-scheme: dark)');
  const type = colorScheme === 'system' ? (prefersDark ? 'dark' : 'light') : colorScheme;
  return useMemo(() => {
    const theme = type === 'dark' ? darkVariableTheme : lightVariableTheme;
    // resolveTheme and useInvertedTheme read themeDark, so light themes carry it too.
    return {...theme, themeDark: dark === 'default' ? undefined : dark};
  }, [type, dark]);
}

function scopeAttributes({colorScheme, dark, light}: Scope) {
  return {
    'data-color-scheme': colorScheme,
    'data-theme-dark': dark,
    'data-theme-light': light,
  };
}

function ScopeProviders({
  scope,
  hasElement,
  children,
}: {
  children: ReactNode;
  hasElement: boolean;
  scope: Scope;
}) {
  const theme = useScopeTheme(scope);
  const {colorScheme, dark, light} = scope;
  const value = useMemo(
    () => ({colorScheme, dark, light, hasElement}),
    [colorScheme, dark, light, hasElement]
  );
  return (
    <ThemeScopeContext value={value}>
      <ThemeProvider theme={theme}>{children}</ThemeProvider>
    </ThemeScopeContext>
  );
}

/**
 * Sets the color scheme and theme variants for a subtree. Values that aren't
 * set come from the nearest parent scope. Requires `@sentry/scraps/theme.css`.
 */
export function ThemeScope({children, ...props}: ThemeScopeProps) {
  const scope = useScope(props);
  return (
    <ScopeProviders scope={scope} hasElement>
      <div {...scopeAttributes(scope)} style={{display: 'contents'}}>
        {children}
      </div>
    </ScopeProviders>
  );
}

/**
 * The root scope. It sets its attributes on `<html>` so the page background
 * and anything portaled into `document.body` follow it.
 */
export function RootThemeScope({children, ...props}: ThemeScopeProps) {
  const scope = useScope(props);
  const {colorScheme, dark, light} = scope;

  useLayoutEffect(() => {
    const root = document.documentElement;
    const attributes = Object.entries(scopeAttributes({colorScheme, dark, light}));
    const previous = attributes.map(([name]) => [name, root.getAttribute(name)] as const);
    for (const [name, value] of attributes) {
      root.setAttribute(name, value);
    }
    return () => {
      for (const [name, value] of previous) {
        if (value === null) {
          root.removeAttribute(name);
        } else {
          root.setAttribute(name, value);
        }
      }
    };
  }, [colorScheme, dark, light]);

  return (
    <ScopeProviders scope={scope} hasElement={false}>
      {children}
    </ScopeProviders>
  );
}

/**
 * Portaled content leaves the scope's element, so it gets the nearest scope's
 * attributes again. The root scope needs no wrapper.
 */
export function ThemeScopePortalContents({children}: {children: ReactNode}) {
  const scope = useContext(ThemeScopeContext);
  if (!scope?.hasElement) {
    return children;
  }
  return (
    <div {...scopeAttributes(scope)} style={{display: 'contents'}}>
      {children}
    </div>
  );
}
