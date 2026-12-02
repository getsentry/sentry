import {readFileSync} from 'node:fs';
import path from 'node:path';

import {darkTheme} from './dark';
import {lightTheme} from './light';
import {shadcnRegistry} from './shadcnRegistry';

const registry = shadcnRegistry();
const [item] = registry.items;

describe('shadcnRegistry', () => {
  it('matches the committed registry.json', () => {
    const committed = JSON.parse(
      readFileSync(path.join(__dirname, '../../registry.json'), 'utf8')
    );

    // Run `pnpm --dir static/packages/scraps build:registry` to update it.
    expect(committed).toEqual(registry);
  });

  it('maps the same shadcn variables in light and dark', () => {
    const {radius, ...light} = item!.cssVars.light;

    expect(radius).toBe(lightTheme.radius.lg);
    expect(Object.keys(item!.cssVars.dark)).toEqual(Object.keys(light));
  });

  it('uses literal Scraps colors', () => {
    const {radius: _radius, ...light} = item!.cssVars.light;

    for (const value of [...Object.values(light), ...Object.values(item!.cssVars.dark)]) {
      expect(value).toMatch(/^#[0-9A-F]{6}$/i);
    }
    expect(light.primary).toBe(
      lightTheme.tokens.interactive.chonky.embossed.accent.background
    );
    expect(item!.cssVars.dark.background).toBe(darkTheme.tokens.background.primary);
  });

  it('exposes every color as a Tailwind theme color', () => {
    for (const name of Object.keys(item!.cssVars.dark)) {
      expect(item!.cssVars.theme).toHaveProperty(`color-${name}`, `var(--${name})`);
    }
  });
});
