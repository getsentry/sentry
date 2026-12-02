// eslint-disable-next-line no-restricted-imports
import color from 'color';

/**
 * Low confidence data is hatched with diagonal stripes in two layers. The
 * stripes on the marks themselves pull the marks toward the background,
 * between thin lines of their full color, and faint lines in the gaps between
 * those stripes mark empty space. Both layers share one geometry, and canvas patterns are
 * anchored to the chart's origin, so the lines run unbroken from marks into
 * empty space.
 */
const STRIPE_WIDTH = 5;
const STRIPE_GAP = 1;
const STRIPE_ROTATION = Math.PI / 4;

/**
 * How strongly a stripe pulls its mark's color toward the background
 */
const STRIPE_STRENGTH = 0.48;

/**
 * Stripes for a low confidence mark, drawn over its fill
 */
export function markStripesDecal(stripeColor: string) {
  return stripesDecal(stripeColor, [STRIPE_WIDTH, STRIPE_GAP]);
}

/**
 * Lines in the gaps between mark stripes, for empty space. The zero-length
 * first dash shifts the lines into those gaps
 */
export function gapLinesDecal(lineColor: string) {
  return stripesDecal(lineColor, [0, STRIPE_WIDTH, STRIPE_GAP, 0]);
}

function stripesDecal(decalColor: string, dashArrayY: number[]) {
  return {
    symbol: 'rect' as const,
    symbolSize: 1,
    dashArrayX: [1, 0],
    dashArrayY,
    rotation: STRIPE_ROTATION,
    color: decalColor,
  };
}

/**
 * The color of the stripes on a mark. It's the background color hard-light
 * blended over the mark at partial strength, computed up front rather than
 * left to a canvas blend mode, because the mark's color under the stripe is
 * known. On a light background that lightens the mark. On a dark one it
 * darkens the mark and keeps its hue
 */
export function markStripeColor(markColor: string, background: string): string {
  const [markRed = 0, markGreen = 0, markBlue = 0] = color(markColor).rgb().array();
  const [backRed = 0, backGreen = 0, backBlue = 0] = color(background).rgb().array();

  return color
    .rgb(
      blendChannel(markRed, backRed),
      blendChannel(markGreen, backGreen),
      blendChannel(markBlue, backBlue)
    )
    .hex();
}

function blendChannel(markChannel: number, backdropChannel: number): number {
  const base = markChannel / 255;
  const top = backdropChannel / 255;
  const blended = top <= 0.5 ? 2 * base * top : 1 - 2 * (1 - base) * (1 - top);

  return Math.round(255 * (base + (blended - base) * STRIPE_STRENGTH));
}
