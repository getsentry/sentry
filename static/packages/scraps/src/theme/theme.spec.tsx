import {expectTypeOf} from 'expect-type';

import {color} from '@sentry/scraps/tokens';

import {darkTheme as baseDarkTheme} from './dark';
import {
  darkTheme,
  darkVariableTheme,
  lightTheme,
  lightVariableTheme,
  themeVariables,
} from './index';
import {lightTheme as baseLightTheme} from './light';

describe.each([lightTheme, darkTheme])('$type theme', theme => {
  describe('getColorPalette', () => {
    it('should return correct amount of colors', () => {
      expect(theme.chart.getColorPalette(2)).toHaveLength(3);
    });

    it('should return all colors when all is passed', () => {
      const colors = theme.chart.getColorPalette('all');

      expect(colors).toHaveLength(18);
    });

    it('should use the generated categorical tokens, then repeat the largest', () => {
      const {categorical} = theme.tokens.dataviz;
      const largest = categorical[10];

      categorical.forEach((palette, index) => {
        expect(theme.chart.getColorPalette(index)).toEqual(palette);
      });
      expect(theme.chart.getColorPalette('all')).toEqual([
        ...largest,
        ...largest.slice(0, 7),
      ]);
    });

    it('should have strict types', () => {
      const colors = theme.chart.getColorPalette(2);

      expectTypeOf(colors).toEqualTypeOf<
        | (typeof baseLightTheme.tokens.dataviz.categorical)[2]
        | (typeof baseDarkTheme.tokens.dataviz.categorical)[2]
      >();
    });
  });

  describe('swatch', () => {
    it('should contain every categorical color except lime', () => {
      const {lime} = color.categorical[theme.type];
      const palette = theme.tokens.dataviz.categorical[10];

      expect(new Set(theme.swatch.values())).toEqual(
        new Set(palette.filter(c => c !== lime))
      );
    });

    it('should have a content color for every background', () => {
      const size = new Set(theme.swatch.values()).size;
      const swatches = Array.from({length: size}, (_, i) =>
        theme.swatch.get(String.fromCharCode(i))
      );

      expect(new Set(swatches.map(({background}) => background)).size).toBe(size);
      for (const {content} of swatches) {
        expect(content).toMatch(/^#[0-9A-F]{6}$/i);
      }
    });
  });

  it('provides focus styles', () => {
    expect(theme.focusRing()).toEqual({
      outline: 'none',
      boxShadow: `0 0 0 0 ${theme.tokens.background.primary}, 0 0 0 2px ${theme.tokens.focus.default}`,
    });
  });
});

it.each([lightTheme, darkTheme])(
  'does not change $type motion based on the environment',
  theme => {
    // Consumers disable animations with MotionGlobalConfig.skipAnimations.
    expect(theme.motion.framer.smooth.fast).toEqual({
      duration: 0.12,
      ease: [0.72, 0, 0.16, 1],
    });
    expect(theme.motion.smooth.fast).toBe('120ms cubic-bezier(0.72, 0, 0.16, 1)');
  }
);

describe.each([
  {theme: lightTheme, variableTheme: lightVariableTheme},
  {theme: darkTheme, variableTheme: darkVariableTheme},
])('$theme.type variable theme', ({theme, variableTheme}) => {
  it('reads tokens and shadows from the theme.css variables', () => {
    expect(variableTheme.tokens).toBe(themeVariables.tokens);
    expect(variableTheme.shadow).toBe(themeVariables.shadow);
  });

  it('builds focus styles from the variables', () => {
    expect(variableTheme.focusRing()).toEqual({
      outline: 'none',
      boxShadow:
        '0 0 0 0 var(--scraps-background-primary), 0 0 0 2px var(--scraps-focus-default)',
    });
  });

  it('keeps the literal values that JavaScript reads', () => {
    expect(variableTheme.type).toBe(theme.type);
    expect(variableTheme.chart).toBe(theme.chart);
    expect(variableTheme.swatch).toBe(theme.swatch);
    expect(variableTheme.colors).toBe(theme.colors);
    expect(variableTheme.level).toBe(theme.level);
  });
});
