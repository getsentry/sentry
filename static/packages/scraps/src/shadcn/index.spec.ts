import {readdirSync, readFileSync} from 'node:fs';
import path from 'node:path';

import {generateShadcnRegistry, shadcnUiFiles} from '.';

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

  it('matches the committed component files', () => {
    const files = shadcnUiFiles();
    const handWritten = ['themeProvider.tsx', 'themeProvider.spec.tsx'];

    // Run `pnpm --dir static/packages/scraps build:registry` to update them.
    for (const file of files) {
      const committed = readFileSync(path.join(__dirname, '../..', file.path), 'utf8');

      expect(withoutFormatting(committed)).toBe(withoutFormatting(file.content));
    }
    expect(readdirSync(path.join(__dirname, 'ui')).sort()).toEqual(
      [...files.map(file => path.basename(file.path)), ...handWritten].sort()
    );
  });

  it('installs each component at its own target', () => {
    const targets = registry.items.flatMap(entry =>
      'files' in entry ? entry.files.map(file => file.target) : []
    );

    expect(new Set(targets).size).toBe(targets.length);
  });

  it('points Tailwind colors at the same variables as the shadcn aliases', () => {
    const {radius: _radius, ...colors} = item.cssVars.light;

    for (const [name, value] of Object.entries(colors)) {
      expect(item.cssVars.theme).toHaveProperty(`color-${name}`, value);
    }
  });
});

/** Ignores how oxfmt wraps an export that doesn't fit on one line. */
function withoutFormatting(source: string) {
  return source.replace(/,(?=\s*\})|\s+/g, '');
}
