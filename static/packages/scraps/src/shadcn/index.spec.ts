import {readFileSync} from 'node:fs';
import path from 'node:path';

import {baseTheme} from '@sentry/scraps/theme';

import {generateShadcnRegistry} from '.';

const registry = generateShadcnRegistry();
const [item] = registry.items;

describe('generateShadcnRegistry', () => {
  it('matches the committed registry.json', () => {
    const committed = JSON.parse(
      readFileSync(path.join(import.meta.dirname, '../../registry.json'), 'utf8')
    );

    // Run `pnpm --dir static/packages/scraps build:registry` to update it.
    expect(committed).toEqual(registry);
  });

  it('only references variables that variables.css declares', () => {
    const css = readFileSync(
      path.join(import.meta.dirname, '../theme/variables.css'),
      'utf8'
    );
    const buttonStyles =
      item.css['@layer base'][':where([data-slot="button"][data-variant="destructive"])'];
    const values = [
      ...Object.entries(item.cssVars.theme)
        .filter(([name]) => !name.startsWith('breakpoint-'))
        .map(([, value]) => value),
      ...Object.values(item.cssVars.light),
      ...Object.values(buttonStyles),
    ];

    for (const value of values) {
      const references = [...value.matchAll(/var\((--scraps-[a-z0-9-]+)\)/g)];

      expect(references.length).toBeGreaterThan(0);
      for (const [, name] of references) {
        expect(css).toContain(`${name}:`);
      }
    }
  });

  it('installs each component item as a re-export of its component', async () => {
    const uiItems = registry.items.flatMap(entry =>
      'files' in entry && entry.type === 'registry:ui' ? [entry] : []
    );
    const targets = uiItems.flatMap(entry => entry.files.map(file => file.target));

    expect(new Set(targets).size).toBe(targets.length);

    for (const entry of uiItems) {
      const component = entry.title.replace(/^Scraps /, '');

      for (const file of entry.files) {
        const module = await import(path.join(import.meta.dirname, '../..', file.path));

        expect(file.target).toBe(`components/ui/${entry.name}.tsx`);
        expect(module).toHaveProperty(component);
      }
    }
  });

  it('points Tailwind colors at the same variables as the shadcn aliases', () => {
    const {radius: _radius, ...colors} = item.cssVars.light;

    expect(item.cssVars.dark).toEqual(item.cssVars.light);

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
