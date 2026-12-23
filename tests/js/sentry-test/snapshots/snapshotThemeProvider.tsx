import type {ReactElement} from 'react';
import {ThemeProvider} from '@emotion/react';

import {darkTheme, lightTheme} from '@sentry/scraps/theme';

import {GlobalStyles} from 'sentry/styles/global';

import type {SnapshotTheme} from './snapshotScenarios';

const THEMES = {light: lightTheme, dark: darkTheme};

export function renderWithSnapshotTheme(
  theme: SnapshotTheme,
  children: ReactElement
): ReactElement {
  return (
    <ThemeProvider theme={THEMES[theme]}>
      <GlobalStyles theme={THEMES[theme]} />
      {children}
    </ThemeProvider>
  );
}
