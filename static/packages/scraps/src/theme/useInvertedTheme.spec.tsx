import type * as React from 'react';
import {ThemeProvider} from '@emotion/react';
import {renderHook} from '@testing-library/react';

import {
  darkAshTheme,
  darkMidnightTheme,
  darkTheme,
  lightTheme,
  lightVariableTheme,
  type Theme,
  useInvertedTheme,
} from './index';

function renderInvertedTheme(theme: Theme) {
  function Wrapper({children}: {children: React.ReactNode}) {
    return <ThemeProvider theme={theme}>{children}</ThemeProvider>;
  }
  return renderHook(useInvertedTheme, {wrapper: Wrapper}).result.current;
}

it.each([
  [lightTheme, darkTheme],
  [darkTheme, lightTheme],
  [darkAshTheme, lightTheme],
])('returns the opposite theme', (theme, oppositeTheme) => {
  expect(renderInvertedTheme(theme)).toBe(oppositeTheme);
});

it.each([
  ['ash' as const, darkAshTheme],
  ['midnight' as const, darkMidnightTheme],
])('inverts a light theme to its %s dark variant', (themeDark, variantTheme) => {
  expect(renderInvertedTheme({...lightTheme, themeDark})).toBe(variantTheme);
  expect(renderInvertedTheme({...lightVariableTheme, themeDark})).toBe(variantTheme);
});
