// eslint-disable-next-line no-restricted-imports
import color, {type ColorInstance} from 'color';

import {bisectBoundary} from 'sentry/utils/number/bisectBoundary';

type Options = {
  /**
   * Multiplies the color's chroma. Shades of a color look grayer than the color
   * itself, so a small boost keeps them reading as the same color
   */
  chromaScale?: number;
};

/**
 * A shade of `baseColor` with at least `minContrast` WCAG contrast against it. The
 * shade keeps the color's OKLCH hue, and only its lightness changes. It's the
 * lightest darker shade that reaches the contrast, or the darkest lighter shade
 * when no darker shade does. OKLCH rather than HSL, because HSL visibly shifts
 * some hues as lightness changes
 */
export function findContrastingColorInHue(
  baseColor: string,
  minContrast: number,
  {chromaScale = 1}: Options = {}
): string {
  const base = color(baseColor);
  const [baseLightness = 0, baseChroma = 0, hue = 0] = withOk(base).oklch().array();
  const chroma = baseChroma * chromaScale;
  const meetsContrast = (lightness: number) =>
    base.contrast(shade(lightness, chroma, hue)) >= minContrast;

  // There's no formula for the lightness that gives a contrast. Contrast comes
  // from sRGB luminance, and the path from OKLCH lightness to luminance runs
  // through a matrix, a cube, a gamma curve, and the gamut fit in `shade`. The
  // contrast does grow steadily as the shade moves away from the base color's
  // lightness, though, so a binary search over lightness finds the shade that
  // just reaches it

  const darker = shade(
    bisectBoundary(0, baseLightness, meetsContrast, 'low'),
    chroma,
    hue
  );
  // Bisection stops a hair short of the boundary, so allow for that
  if (base.contrast(darker) >= minContrast - 0.01) {
    return darker.hex();
  }

  return shade(
    bisectBoundary(baseLightness, 100, meetsContrast, 'high'),
    chroma,
    hue
  ).hex();
}

/**
 * The OKLCH color with as much of `chroma` as sRGB can show. Converting to sRGB
 * clips each channel separately, which shifts the hue, so this lowers the chroma
 * until the color fits instead
 */
function shade(lightness: number, chroma: number, hue: number): ColorInstance {
  const fromOklch = (candidate: number) =>
    color([lightness, candidate, hue], OKLCH_MODEL);

  const fits = (candidate: number) => {
    const oklch = fromOklch(candidate);
    const [l1 = 0, a1 = 0, b1 = 0] = withOk(oklch).oklab().array();
    const [l2 = 0, a2 = 0, b2 = 0] = withOk(oklch.rgb()).oklab().array();
    return Math.hypot(l1 - l2, a1 - a2, b1 - b2) < GAMUT_TOLERANCE;
  };

  return fromOklch(fits(chroma) ? chroma : bisectBoundary(0, chroma, fits, 'low'));
}

/**
 * How far clipping to sRGB can move a color before it counts as out of gamut,
 * in `color`'s OKLab units, where lightness runs from 0 to 100
 */
const GAMUT_TOLERANCE = 0.05;

// `color` supports OKLab and OKLCH, but its types don't list them
const OKLCH_MODEL = 'oklch' as Parameters<typeof color>[1];
type OkColorInstance = ColorInstance & {oklab(): ColorInstance; oklch(): ColorInstance};
function withOk(instance: ColorInstance): OkColorInstance {
  return instance as OkColorInstance;
}
