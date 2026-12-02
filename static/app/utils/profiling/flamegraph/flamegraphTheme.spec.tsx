import {darkTheme, lightTheme, themeVariables, type Theme} from '@sentry/scraps/theme';

import {makeDarkFlamegraphTheme, makeLightFlamegraphTheme} from './flamegraphTheme';

function withVariables(theme: Theme): Theme {
  // SentryTheme still types dataviz tokens as literal hex tuples.
  return {...theme, ...themeVariables} as unknown as Theme;
}

describe('flamegraphTheme', () => {
  it.each([
    {type: 'light', theme: lightTheme, makeTheme: makeLightFlamegraphTheme},
    {type: 'dark', theme: darkTheme, makeTheme: makeDarkFlamegraphTheme},
  ])(
    'uses literal colors when the $type theme has var() tokens',
    ({theme, makeTheme}) => {
      const {COLORS} = makeTheme(withVariables(theme));
      const expected = makeTheme(theme).COLORS;

      expect(COLORS.LABEL_FONT_COLOR).toBe(expected.LABEL_FONT_COLOR);
      expect(COLORS.GRID_FRAME_BACKGROUND_COLOR).toBe(
        expected.GRID_FRAME_BACKGROUND_COLOR
      );
      expect(COLORS.FRAME_APPLICATION_COLOR).toEqual(expected.FRAME_APPLICATION_COLOR);
      expect(COLORS.FRAME_APPLICATION_COLOR.every(Number.isFinite)).toBe(true);
    }
  );
});
