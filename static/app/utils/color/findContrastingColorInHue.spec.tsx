// eslint-disable-next-line no-restricted-imports
import color from 'color';

import {findContrastingColorInHue} from './findContrastingColorInHue';

describe('findContrastingColorInHue', () => {
  it.each([
    {base: '#7553ff', shade: '#310086'},
    {base: '#f03a9c', shade: '#7A004A'},
    {base: '#f9a03f', shade: '#8F5200'},
    {base: '#2a9d8f', shade: '#004B44'},
  ])('darkens $base to the contrast', ({base, shade}) => {
    const found = findContrastingColorInHue(base, 3, {chromaScale: 1.15});

    expect(found).toBe(shade);
    expect(color(base).contrast(color(found))).toBeGreaterThanOrEqual(3);
  });

  it('lightens colors too dark to reach the contrast by darkening', () => {
    expect(findContrastingColorInHue('#1d3557', 3, {chromaScale: 1.15})).toBe('#5F7FAB');
  });

  it('reaches the contrast', () => {
    const shade = findContrastingColorInHue('#7553ff', 4.5);

    expect(color('#7553ff').contrast(color(shade))).toBeGreaterThanOrEqual(4.5);
  });
});
