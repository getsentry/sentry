import {readFileSync} from 'node:fs';
import path from 'node:path';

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
      ...Object.values(item.cssVars.theme),
      ...Object.values(item.cssVars.light),
    ];

    for (const value of values) {
      const [, name] = value.match(/^var\((--scraps-[a-z0-9-]+)\)$/) ?? [];

      expect(name).toBeDefined();
      expect(css).toContain(`${name}:`);
    }
  });

  it('installs each component item as a re-export of its component', async () => {
    const uiItems = registry.items.flatMap(entry =>
      'files' in entry && entry.type === 'registry:ui' ? [entry] : []
    );
    const targets = uiItems.flatMap(entry => entry.files.map(file => file.target));

    expect(new Set(targets).size).toBe(targets.length);

    for (const entry of uiItems) {
      for (const file of entry.files) {
        const component = entry.title.replace(/^Scraps /, '');
        const module = await import(path.join(__dirname, '../..', file.path));

        expect(file.target).toBe(`components/ui/${entry.name}.tsx`);
        expect(module).toHaveProperty(component);
      }
    }
  });

  it('points Tailwind colors at the same variables as the shadcn aliases', () => {
    const {radius: _radius, ...colors} = item.cssVars.light;

    for (const [name, value] of Object.entries(colors)) {
      expect(item.cssVars.theme).toHaveProperty(`color-${name}`, value);
    }
  });
});
