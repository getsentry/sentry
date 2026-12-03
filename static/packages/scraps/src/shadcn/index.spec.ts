import {readdirSync, readFileSync} from 'node:fs';
import path from 'node:path';

import {generateShadcnRegistry} from '.';

const uiDir = path.join(__dirname, 'ui');
const uiFiles = readdirSync(uiDir)
  .sort()
  .map(name => ({name, source: readFileSync(path.join(uiDir, name), 'utf8')}));
const registry = generateShadcnRegistry(uiFiles);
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

  it('rejects a component file that is not one export with its props type', () => {
    const flex = {
      name: 'flex.tsx',
      source: "export {Flex} from '@sentry/scraps/layout';\n",
    };

    expect(() => generateShadcnRegistry([flex])).toThrow(
      'src/shadcn/ui/flex.tsx must be a summary comment'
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
