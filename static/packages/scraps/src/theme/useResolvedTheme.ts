import {useMemo} from 'react';
import {useTheme} from '@emotion/react';

import {
  darkAshTheme,
  darkMidnightTheme,
  darkTheme,
  lightTheme,
  type SentryTheme,
} from './theme';

const darkThemes = {default: darkTheme, ash: darkAshTheme, midnight: darkMidnightTheme};

/**
 * Returns `theme` with literal color values for its `type` and `themeDark`.
 * Theme tokens can be `var(--scraps-*)` strings, which only resolve inside CSS,
 * so use this wherever a theme value leaves a stylesheet: ECharts options,
 * canvas drawing, the `color` library, or numeric parsing.
 */
export function resolveTheme(theme: SentryTheme): SentryTheme {
  const literalTheme =
    theme.type === 'light' ? lightTheme : darkThemes[theme.themeDark ?? 'default'];
  if (theme.tokens === literalTheme.tokens) {
    return theme;
  }
  return {
    ...theme,
    tokens: literalTheme.tokens,
    shadow: literalTheme.shadow,
    focusRing: literalTheme.focusRing,
  };
}

/**
 * The current Emotion theme with literal color values. See `resolveTheme`.
 */
export function useResolvedTheme(): SentryTheme {
  const theme = useTheme();
  return useMemo(() => resolveTheme(theme), [theme]);
}
