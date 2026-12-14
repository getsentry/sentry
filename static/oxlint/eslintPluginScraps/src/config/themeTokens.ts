/**
 * Theme token values, read from the theme files that design-engineering
 * generates into Scraps, so the values stay in sync with the theme.
 *
 * - `variables.css` holds every token's value as a `--scraps-*` variable.
 * - `variables.tsx` maps each color token's theme path to its variable.
 *
 * Colors use their light color scheme values.
 */

// oxlint-disable-next-line import/no-nodejs-modules -- Linter rules run in Node.js.
import {readFileSync} from 'node:fs';

import {parseRootCustomProperties} from '../ast/extractor/css.ts';

import {getRawValueScale, RAW_VALUE_SCALES} from './rawValues.ts';
import {findRuleForToken} from './tokenRules.ts';

const THEME_DIRECTORY = new URL(
  '../../../../packages/scraps/src/theme/',
  import.meta.url
);

/**
 * Variable prefixes of the size and typography scales, and their theme paths,
 * such as `--scraps-font-line-height-` for `font.lineHeight`.
 */
const SCALE_PREFIXES = [...RAW_VALUE_SCALES].flatMap(({theme}) => {
  const path = theme.replace(/^theme\./, '');
  if (path === 'tokens') {
    return [];
  }
  const variable = path.replace(/[A-Z.]/g, char =>
    char === '.' ? '-' : `-${char.toLowerCase()}`
  );
  return [[`--scraps-${variable}-`, path] as const];
});

/** Color token groups to suggest. Interactive, dataviz, and syntax tokens are for specific components. */
const SUGGESTED_GROUPS = new Set([
  'background',
  'border',
  'content',
  'focus',
  'graphics',
]);

const FONT_WEIGHTS: Record<string, string> = {normal: '400', bold: '700'};

const hex = (value: number) => Math.round(value).toString(16).padStart(2, '0');

/** Normalize a CSS value so equal colors, lengths, and numbers compare equal. */
export function normalizeCssValue(value: string): string {
  const lower = value.trim().toLowerCase();
  const short = lower.match(/^#([\da-f])([\da-f])([\da-f])([\da-f])?$/);
  if (short) {
    const digits = short.slice(1).filter(digit => digit !== undefined);
    return normalizeCssValue(`#${digits.map(digit => digit + digit).join('')}`);
  }
  if (/^#[\da-f]{8}$/.test(lower) && lower.endsWith('ff')) {
    return lower.slice(0, 7);
  }
  const rgb = lower.match(
    /^rgba?\(\s*(\d+)[\s,]+(\d+)[\s,]+(\d+)(?:\s*[,/]\s*([\d.]+)(%?))?\s*\)$/
  );
  if (rgb) {
    const [, red, green, blue, alpha, percent] = rgb;
    const opacity = alpha === undefined ? 1 : Number(alpha) / (percent ? 100 : 1);
    return normalizeCssValue(
      `#${hex(Number(red))}${hex(Number(green))}${hex(Number(blue))}${hex(opacity * 255)}`
    );
  }
  const number = lower.match(/^(\d*\.?\d+)([a-z%]*)$/);
  if (number) {
    return `${Number(number[1])}${number[2]}`;
  }
  return FONT_WEIGHTS[lower] ?? lower;
}

/** Map each `--scraps-*` variable in `variables.tsx` to its path under `theme.tokens`. */
function readColorTokenPaths(source: string): Map<string, string> {
  const paths = new Map<string, string>();
  const groups = new Set<string>();
  const stack: string[] = [];
  const lines = source
    .replace(/\/\*[\s\S]*?\*\//g, '')
    // Join values that the formatter wrapped onto the next line.
    .replace(/:\s*\n\s*'var\(/g, ": 'var(")
    .split('\n');
  for (const line of lines) {
    const key = line.match(/^\s*(?:export\s+)?(?:const\s+)?'?([\w$-]+)'?\s*[:=]\s*/);
    const leaf = line.match(/'var\((--scraps-[\w-]+)\)'/);
    if (key && /\{\s*$/.test(line)) {
      stack.push(key[1]!);
    } else if (key && leaf) {
      paths.set(leaf[1]!, [...stack, key[1]].join('.'));
    } else if (/^\s*\}/.test(line)) {
      stack.pop();
    } else if (stack.at(-1) === 'tokens') {
      const group = line.match(/^\s*(\w+),\s*$/);
      if (group) {
        groups.add(group[1]!);
      }
    }
  }
  return new Map(
    [...paths].flatMap(([variable, path]) =>
      groups.has(path.split('.')[0]!) ? [[variable, `tokens.${path}`]] : []
    )
  );
}

interface ThemeToken {
  /** Path under `theme`, such as `space.md` or `tokens.content.primary`. */
  path: string;
  value: string;
}

/** Every theme token with a single CSS value, in theme order. */
export function readThemeTokens(directory: URL = THEME_DIRECTORY): ThemeToken[] {
  const colorPaths = readColorTokenPaths(
    readFileSync(new URL('variables.tsx', directory), 'utf8')
  );
  // `:root` rules hold the light color scheme values.
  const values = parseRootCustomProperties(
    readFileSync(new URL('variables.css', directory), 'utf8')
  );
  const tokens: ThemeToken[] = [];
  for (const [variable, path] of colorPaths) {
    const value = values.get(variable);
    if (value !== undefined) {
      tokens.push({path, value});
    }
  }
  for (const [variable, value] of values) {
    if (colorPaths.has(variable)) {
      continue;
    }
    const scale = SCALE_PREFIXES.find(([prefix]) => variable.startsWith(prefix));
    if (scale) {
      const name = variable.slice(scale[0].length).replaceAll('-', '.');
      tokens.push({path: `${scale[1]}.${name}`, value});
    }
  }
  return tokens;
}

let tokensByValue: Map<string, ThemeToken[]> | undefined;

/**
 * Theme tokens whose value equals `value` and that fit `property`: tokens on
 * the property's scale, and for colors, tokens whose semantic category allows
 * the property.
 */
export function findMatchingTokens(property: string, value: string): string[] {
  const scale = getRawValueScale(property);
  if (!scale) {
    return [];
  }
  tokensByValue ??= Map.groupBy(readThemeTokens(), token =>
    normalizeCssValue(token.value)
  );
  const prefix = `${scale.theme.replace(/^theme\./, '')}.`;
  const matches = (tokensByValue.get(normalizeCssValue(value)) ?? []).flatMap(
    ({path}) => {
      if (!path.startsWith(prefix)) {
        return [];
      }
      if (prefix === 'tokens.') {
        const tokenPath = path.slice(prefix.length);
        if (
          !SUGGESTED_GROUPS.has(tokenPath.split('.')[0]!) ||
          !findRuleForToken(tokenPath)?.allowedProperties.has(property)
        ) {
          return [];
        }
      }
      return [path];
    }
  );
  // Most text is set in the sans font, so its weights come first. Editors and
  // --fix-suggestions apply the first suggestion.
  return matches.sort((a, b) => Number(isMono(a)) - Number(isMono(b)));
}

function isMono(path: string) {
  return path.startsWith('font.weight.mono.');
}
