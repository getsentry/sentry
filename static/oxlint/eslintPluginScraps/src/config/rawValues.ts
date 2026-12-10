/**
 * Raw value configuration.
 *
 * Maps each CSS property that has a theme token scale to that scale: where its
 * tokens live on the theme, and what a hardcoded value for it looks like.
 */

import {PROPERTY_TO_RULE} from './tokenRules.ts';

export interface RawValueScale {
  /** Matches one component of a CSS value, such as `8px` or `#fff`. */
  matches: (component: string) => boolean;
  /** Theme path that holds the tokens, used in error messages. */
  theme: string;
}

const COLOR = /^(?:#(?:[\da-f]{3,4}|[\da-f]{6}|[\da-f]{8})|(?:rgba?|hsla?)\(.*\))$/i;
const NUMBER = /^(?:\d+|\d*\.\d+)$/;
// `em` scales with the parent's font size, which no token does.
const LENGTH = /^(?:\d+|\d*\.\d+)(?:px|rem)$/i;
// Unitless and unit zeros never need a token.
const ZERO = /^(?:0+|0*\.0+)(?:px|rem)?$/i;
const FONT_WEIGHT = /^(?:\d{3}|bold|normal)$/i;

const isLength = (component: string) => LENGTH.test(component) && !ZERO.test(component);

// `rgb(var(--channels))` takes its color from a variable, so it isn't hardcoded.
const color: RawValueScale = {
  theme: 'theme.tokens',
  matches: c => COLOR.test(c) && !/\bvar\(/i.test(c),
};
const space: RawValueScale = {theme: 'theme.space', matches: isLength};
const radius: RawValueScale = {theme: 'theme.radius', matches: isLength};
const border: RawValueScale = {theme: 'theme.border', matches: isLength};
const fontSize: RawValueScale = {theme: 'theme.font.size', matches: isLength};
const fontWeight: RawValueScale = {
  theme: 'theme.font.weight',
  matches: c => FONT_WEIGHT.test(c),
};
const lineHeight: RawValueScale = {
  theme: 'theme.font.lineHeight',
  matches: c => !ZERO.test(c) && (NUMBER.test(c) || isLength(c)),
};

const sides = (prefix: string, suffix = '') => [
  `${prefix}${suffix}`,
  ...['top', 'right', 'bottom', 'left'].map(side => `${prefix}-${side}${suffix}`),
  ...['block', 'inline'].flatMap(axis => [
    `${prefix}-${axis}${suffix}`,
    `${prefix}-${axis}-start${suffix}`,
    `${prefix}-${axis}-end${suffix}`,
  ]),
];

const corners = [
  'border-radius',
  ...['top-left', 'top-right', 'bottom-left', 'bottom-right'].map(
    corner => `border-${corner}-radius`
  ),
  ...['start-start', 'start-end', 'end-start', 'end-end'].map(
    corner => `border-${corner}-radius`
  ),
];

const SCALES = new Map<string, RawValueScale>(
  (
    [
      [PROPERTY_TO_RULE.keys(), color],
      [[...sides('margin'), ...sides('padding'), 'gap', 'row-gap', 'column-gap'], space],
      [corners, radius],
      [sides('border', '-width'), border],
      [['font-size'], fontSize],
      [['font-weight'], fontWeight],
      [['line-height'], lineHeight],
    ] as const
  ).flatMap(([properties, scale]) =>
    Array.from(properties, property => [property, scale])
  )
);

/** Every token scale, once each. */
export const RAW_VALUE_SCALES = new Set(SCALES.values());

/** The token scale for a normalized CSS property, if the theme has one. */
export function getRawValueScale(property: string): RawValueScale | undefined {
  return SCALES.get(property);
}
