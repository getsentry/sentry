type OnVibrant = {dark: string; light: string};

/**
 * Swatch colors, currently used for letter avatars. They are deliberately separate
 * from the `dataviz` tokens, so that chart palette updates don't recolor avatars.
 *
 * `makeSwatch` picks a color by its position, so adding, removing, or reordering
 * entries changes the color of existing avatars. Keep both modes in the same order,
 * so that an identifier keeps its hue across modes.
 */
export const SWATCH_PALETTE_LIGHT = {
  blurple: '#7553FF',
  green: '#67C800',
  indigo: '#3A1873',
  magenta: '#B82D90',
  orange: '#FF9838',
  pink: '#F0369A',
  plum: '#7C2282',
  purple: '#5533B2',
  salmon: '#FA6769',
  yellow: '#FFD00E',
};

export const SWATCH_PALETTE_DARK: typeof SWATCH_PALETTE_LIGHT = {
  blurple: '#7553FF',
  green: '#67C800',
  indigo: '#50219C',
  magenta: '#B0009C',
  orange: '#FF9838',
  pink: '#F0369A',
  plum: '#7C2282',
  purple: '#5D3EB2',
  salmon: '#FA6769',
  yellow: '#FFD00E',
};

/**
 * Hardcoded contrast mapping for swatch palette colors.
 * Colors that need light (white) text on top vs dark (black) text.
 */
const SWATCH_CONTRAST_MAP: Record<string, 'light' | 'dark'> = {
  blurple: 'light',
  purple: 'light',
  indigo: 'light',
  plum: 'light',
  magenta: 'light',
  pink: 'light',
  salmon: 'dark',
  orange: 'dark',
  yellow: 'dark',
  green: 'dark',
};

function hashIdentifier(identifier: string): number {
  let hash = 0;
  for (let i = 0; i < identifier.length; i++) {
    hash += identifier.charCodeAt(i);
  }
  return hash;
}

export type Swatch = ReturnType<typeof makeSwatch>;

export function makeSwatch(palette: Record<string, string>, onVibrant: OnVibrant) {
  const entries = Object.entries(palette);
  const swatchColors = entries.map(([key, hex]) => ({
    background: hex,
    // oxlint-disable-next-line typescript/no-non-null-assertion -- Swatch palettes use the keys in this contrast map.
    content: onVibrant[SWATCH_CONTRAST_MAP[key]!],
  }));
  const colorSet: ReadonlySet<string> = Object.freeze(
    new Set(entries.map(([, hex]) => hex))
  );

  return {
    /**
     * Given a string input, deterministically pick a single color from the
     * swatch palette. Returns both the background color and the correct
     * contrasting content (text) color.
     *
     * The same input always produces the same color pair.
     */
    get(input: string): {background: string; content: string} {
      const index = hashIdentifier(input ?? '') % swatchColors.length;
      // oxlint-disable-next-line typescript/no-non-null-assertion -- Modulo selects an entry from the non-empty swatch palette.
      return {...swatchColors[index]!};
    },

    /**
     * Returns an iterator over the swatch palette values.
     *
     * The iteration order should not be relied on as an API detail.
     * To deterministically pick a color for a given input, use
     * `get(input)` instead.
     */
    values(): IterableIterator<string> {
      return colorSet.values();
    },
  };
}
