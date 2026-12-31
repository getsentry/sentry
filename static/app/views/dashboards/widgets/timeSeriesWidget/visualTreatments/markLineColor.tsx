import memoize from 'lodash/memoize';

import {findContrastingColorInHue} from 'sentry/utils/color/findContrastingColorInHue';

/**
 * WCAG contrast between a mark and its lines. Enough to read as a hatch, but
 * the tooltip also flags low confidence, so the hatch isn't the only signal
 */
const LINE_CONTRAST = 4;

/**
 * Chroma boost for the line color, so the lines read as the same color as the
 * mark rather than a gray
 */
const LINE_CHROMA_BOOST = 1.15;

/**
 * The color of the hatch lines on a mark: a shade of the mark's color with
 * `LINE_CONTRAST` against it. Memoized, because the contrast search is costly
 * and charts reuse a small set of colors, such as a heat map's cells
 */
export const markLineColor = memoize((markColor: string): string =>
  findContrastingColorInHue(markColor, LINE_CONTRAST, {chromaScale: LINE_CHROMA_BOOST})
);
