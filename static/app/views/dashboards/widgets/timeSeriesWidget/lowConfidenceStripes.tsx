// eslint-disable-next-line no-restricted-imports
import color from 'color';

/**
 * Low confidence data is hatched with thin diagonal lines. Lines on bars and
 * areas are a contrasting shade of the mark's color. Canvas patterns are
 * anchored to the chart's origin, so the lines line up across marks.
 */
const LINE_WIDTH = 1;
const LINE_GAP = 5;
const LINE_ROTATION = Math.PI / 4;

/**
 * WCAG contrast between a mark and its lines. Enough to read as a hatch at a
 * glance, short of 4.5:1, where the darkest shade of the blurple mark can't
 * reach and its lines would turn light. The tooltip also flags low
 * confidence, so the hatch isn't the only signal
 */
const LINE_CONTRAST = 4;

/**
 * Chroma boost for the line color, so the lines read as the same color as the
 * mark rather than a gray
 */
const LINE_CHROMA_BOOST = 1.15;

/**
 * Share of the text color in a line's low confidence stretches where several
 * lines share the chart: darker in the light theme and lighter in the dark one
 */
const STRETCH_TEXT_SHARE = 0.4;

/**
 * Hatch lines for a low confidence mark, drawn over its fill
 */
export function hatchLinesDecal(lineColor: string) {
  return {
    symbol: 'rect' as const,
    symbolSize: 1,
    dashArrayX: [1, 0],
    dashArrayY: [LINE_WIDTH, LINE_GAP],
    rotation: LINE_ROTATION,
    color: lineColor,
  };
}

/**
 * The color of the hatch lines on a mark: the mark's hue in OKLCH, with the
 * lightness solved for `LINE_CONTRAST` against the mark. Darker when that
 * contrast is reachable, lighter only when the mark is too dark. OKLCH rather
 * than HSL, because HSL visibly shifts some hues as lightness changes
 */
export function markLineColor(markColor: string): string {
  const [red = 0, green = 0, blue = 0] = color(markColor).rgb().array();
  const mark: RGB = [red / 255, green / 255, blue / 255];
  const [markLightness, markChroma, hue] = rgbToOklch(mark);
  const chroma = markChroma * LINE_CHROMA_BOOST;

  const meetsContrast = (lightness: number) =>
    contrast(mark, oklchToRgb(lightness, chroma, hue)) >= LINE_CONTRAST;

  const darker = oklchToRgb(bisect(0, markLightness, meetsContrast, 'low'), chroma, hue);
  const line =
    contrast(mark, darker) >= LINE_CONTRAST - 0.01
      ? darker
      : oklchToRgb(bisect(markLightness, 1, meetsContrast, 'high'), chroma, hue);

  return color.rgb(line.map(channel => Math.round(channel * 255))).hex();
}

/**
 * The color of a line's low confidence stretches where several lines share
 * the chart: the line's color mixed with the text color in OKLCH, keeping the
 * line's hue, as browsers mix a color with a near gray in
 * `color-mix(in oklch, …)`
 */
export function lowConfidenceLineColor(lineColor: string, textColor: string): string {
  const [lineLightness, lineChroma, hue] = oklchOf(lineColor);
  const [textLightness, textChroma] = oklchOf(textColor);
  const mix = (from: number, to: number) => from + (to - from) * STRETCH_TEXT_SHARE;

  const stretch = oklchToRgb(
    mix(lineLightness, textLightness),
    mix(lineChroma, textChroma),
    hue
  );

  return color.rgb(stretch.map(channel => Math.round(channel * 255))).hex();
}

type RGB = [red: number, green: number, blue: number];

function oklchOf(css: string): [number, number, number] {
  const [red = 0, green = 0, blue = 0] = color(css).rgb().array();

  return rgbToOklch([red / 255, green / 255, blue / 255]);
}

/**
 * Bisects for the edge of the range where `meets` holds. `side` says whether
 * `meets` holds at the `low` or the `high` end of the range
 */
function bisect(
  low: number,
  high: number,
  meets: (value: number) => boolean,
  side: 'low' | 'high'
): number {
  for (let step = 0; step < 30; step++) {
    const middle = (low + high) / 2;
    if (meets(middle) === (side === 'low')) {
      low = middle;
    } else {
      high = middle;
    }
  }

  return side === 'low' ? low : high;
}

function toLinear(channel: number): number {
  return channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4;
}

function toGamma(channel: number): number {
  return channel <= 0.0031308 ? 12.92 * channel : 1.055 * channel ** (1 / 2.4) - 0.055;
}

function luminance([red, green, blue]: RGB): number {
  return 0.2126 * toLinear(red) + 0.7152 * toLinear(green) + 0.0722 * toLinear(blue);
}

function contrast(first: RGB, second: RGB): number {
  const [lighter, darker] = [luminance(first), luminance(second)].sort(
    (a, b) => b - a
  ) as [number, number];

  return (lighter + 0.05) / (darker + 0.05);
}

function rgbToOklch([red, green, blue]: RGB): [number, number, number] {
  const [r, g, b] = [toLinear(red), toLinear(green), toLinear(blue)];
  const l = Math.cbrt(0.4122214708 * r + 0.5363618607 * g + 0.0514459929 * b);
  const m = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b);
  const s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b);

  const a = 1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s;
  const bAxis = 0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s;

  return [
    0.2104542553 * l + 0.793617785 * m - 0.0040720468 * s,
    Math.hypot(a, bAxis),
    Math.atan2(bAxis, a),
  ];
}

function oklchToLinearRgb(lightness: number, chroma: number, hue: number): RGB {
  const a = chroma * Math.cos(hue);
  const b = chroma * Math.sin(hue);
  const l = (lightness + 0.3963377774 * a + 0.2158037573 * b) ** 3;
  const m = (lightness - 0.1055613458 * a - 0.0638541728 * b) ** 3;
  const s = (lightness - 0.0894841775 * a - 1.291485548 * b) ** 3;

  return [
    4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
    -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
    -0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s,
  ];
}

/**
 * Converts to sRGB, reducing chroma until the color fits in sRGB
 */
function oklchToRgb(lightness: number, chroma: number, hue: number): RGB {
  const fits = (candidate: number) =>
    oklchToLinearRgb(lightness, candidate, hue).every(
      channel => channel >= -1e-4 && channel <= 1 + 1e-4
    );
  const fittedChroma = fits(chroma) ? chroma : bisect(0, chroma, fits, 'low');

  return oklchToLinearRgb(lightness, fittedChroma, hue).map(channel =>
    toGamma(Math.min(1, Math.max(0, channel)))
  ) as RGB;
}
