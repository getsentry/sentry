import {readFileSync} from 'node:fs';
import path from 'node:path';

import {baseTheme} from '@sentry/scraps/theme';

import {generateShadcnRegistry} from '.';

const registry = generateShadcnRegistry();
const [item] = registry.items;

describe('generateShadcnRegistry', () => {
  it('matches the committed registry.json', () => {
    const committed = JSON.parse(
      readFileSync(path.join(__dirname, '../../registry.json'), 'utf8')
    );

    // Run `pnpm --dir static/packages/scraps build:registry` to update it.
    expect(committed).toEqual(registry);
  });

  it('only references variables that theme.css declares', () => {
    const css = readFileSync(path.join(__dirname, '../theme/variables.css'), 'utf8');
    const values = [
      ...Object.entries(item.cssVars.theme)
        .filter(([name]) => !name.startsWith('breakpoint-'))
        .map(([, value]) => value),
      ...Object.values(item.cssVars.light),
    ];

    for (const value of values) {
      const [, name] = value.match(/^var\((--scraps-[a-z0-9-]+)\)$/) ?? [];

      expect(name).toBeDefined();
      expect(css).toContain(`${name}:`);
    }
  });

  it('points Tailwind colors at the same variables as the shadcn aliases', () => {
    const {radius: _radius, ...colors} = item.cssVars.light;

    for (const [name, value] of Object.entries(colors)) {
      expect(item.cssVars.theme).toHaveProperty(`color-${name}`, value);
    }
  });

  it("sets Tailwind's breakpoints to the Scraps theme breakpoints", () => {
    const {'2xs': _zero, ...breakpoints} = baseTheme.breakpoints;

    expect(
      Object.fromEntries(
        Object.entries(item.cssVars.theme).filter(([name]) =>
          name.startsWith('breakpoint-')
        )
      )
    ).toEqual(
      Object.fromEntries(
        Object.entries(breakpoints).map(([name, value]) => [`breakpoint-${name}`, value])
      )
    );
  });
});
