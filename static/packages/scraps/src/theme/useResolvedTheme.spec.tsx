import type * as React from 'react';
import {ThemeProvider} from '@emotion/react';
import {renderHook} from '@testing-library/react';

import {
  darkAshTheme,
  darkMidnightTheme,
  darkTheme,
  lightTheme,
  resolveTheme,
  themeVariables,
  useResolvedTheme,
  type Theme,
} from './index';

function withVariables(theme: Theme): Theme {
  // SentryTheme still types dataviz tokens as literal hex tuples.
  return {...theme, ...themeVariables} as unknown as Theme;
}

describe('resolveTheme', () => {
  it.each([lightTheme, darkTheme])('returns a literal $type theme unchanged', theme => {
    expect(resolveTheme(theme)).toBe(theme);
  });

  it.each([lightTheme, darkTheme])('resolves var() tokens for the $type theme', theme => {
    const resolved = resolveTheme(withVariables(theme));

    expect(resolved.tokens).toBe(theme.tokens);
    expect(resolved.shadow).toBe(theme.shadow);
    expect(resolved.focusRing()).toEqual(theme.focusRing());
  });

  it.each([darkAshTheme, darkMidnightTheme])(
    'resolves var() tokens for the $themeDark theme',
    theme => {
      const resolved = resolveTheme(withVariables(theme));

      expect(resolved.tokens).toBe(theme.tokens);
      expect(resolved.focusRing()).toEqual(theme.focusRing());
    }
  );

  it('ignores themeDark in light mode', () => {
    const theme = {...withVariables(lightTheme), themeDark: 'midnight' as const};

    expect(resolveTheme(theme).tokens).toBe(lightTheme.tokens);
  });

  it('keeps fields that are not tokens', () => {
    const motion = {...darkTheme.motion};
    const theme = {...withVariables(darkTheme), motion};

    expect(resolveTheme(theme).motion).toBe(motion);
  });
});

it.each([lightTheme, darkTheme])('useResolvedTheme resolves the $type theme', theme => {
  function Wrapper({children}: {children: React.ReactNode}) {
    return <ThemeProvider theme={withVariables(theme)}>{children}</ThemeProvider>;
  }

  const {result} = renderHook(useResolvedTheme, {wrapper: Wrapper});

  expect(result.current.tokens).toBe(theme.tokens);
});
