import type * as React from 'react';
import {ThemeProvider} from '@emotion/react';
import {renderHook} from '@testing-library/react';

import {
  darkAshTheme,
  darkMidnightTheme,
  darkTheme,
  darkVariableTheme,
  lightTheme,
  lightVariableTheme,
  resolveTheme,
  useResolvedTheme,
} from './index';

const themes = [
  {theme: lightTheme, variableTheme: lightVariableTheme},
  {theme: darkTheme, variableTheme: darkVariableTheme},
];

describe('resolveTheme', () => {
  it.each([lightTheme, darkTheme])('returns a literal $type theme unchanged', theme => {
    expect(resolveTheme(theme)).toBe(theme);
  });

  it.each(themes)(
    'resolves var() tokens for the $theme.type theme',
    ({theme, variableTheme}) => {
      const resolved = resolveTheme(variableTheme);

      expect(resolved.tokens).toBe(theme.tokens);
      expect(resolved.shadow).toBe(theme.shadow);
      expect(resolved.focusRing()).toEqual(theme.focusRing());
    }
  );

  it.each([darkAshTheme, darkMidnightTheme])(
    'resolves var() tokens for the $themeDark theme',
    theme => {
      const resolved = resolveTheme({...darkVariableTheme, themeDark: theme.themeDark});

      expect(resolved.tokens).toBe(theme.tokens);
      expect(resolved.focusRing()).toEqual(theme.focusRing());
    }
  );

  it('ignores themeDark in light mode', () => {
    const theme = {...lightVariableTheme, themeDark: 'midnight' as const};

    expect(resolveTheme(theme).tokens).toBe(lightTheme.tokens);
  });

  it('keeps fields that are not tokens', () => {
    const motion = {...darkTheme.motion};
    const theme = {...darkVariableTheme, motion};

    expect(resolveTheme(theme).motion).toBe(motion);
  });
});

it.each(themes)(
  'useResolvedTheme resolves the $theme.type theme',
  ({theme, variableTheme}) => {
    function Wrapper({children}: {children: React.ReactNode}) {
      return <ThemeProvider theme={variableTheme}>{children}</ThemeProvider>;
    }

    const {result} = renderHook(useResolvedTheme, {wrapper: Wrapper});

    expect(result.current.tokens).toBe(theme.tokens);
  }
);
