import {readdirSync, readFileSync} from 'node:fs';
import path from 'node:path';

import {baseTheme} from '@sentry/scraps/theme';

import {generateShadcnRegistry} from '.';

const uiDir = path.join(import.meta.dirname, 'ui');
const uiFiles = readdirSync(uiDir)
  .sort()
  .map(name => ({name, source: readFileSync(path.join(uiDir, name), 'utf8')}));
const registry = generateShadcnRegistry(uiFiles);
const [item] = registry.items;

describe('generateShadcnRegistry', () => {
  it('matches the committed registry.json', () => {
    const committed = JSON.parse(
      readFileSync(path.join(import.meta.dirname, '../../registry.json'), 'utf8')
    );

    // Run `pnpm --dir static/packages/scraps build:registry` to update it.
    expect(committed).toEqual(registry);
  });

  it('only references variables that theme.css declares', () => {
    const css = readFileSync(
      path.join(import.meta.dirname, '../theme/variables.css'),
      'utf8'
    );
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

  it.each([
    [
      'without its props type',
      "// A flexbox layout.\nexport {Flex} from '@sentry/scraps/layout';\n",
    ],
    [
      'whose summary has no period',
      "// A flexbox layout\nexport {Flex, type FlexProps} from '@sentry/scraps/layout';\n",
    ],
  ])('rejects a component file %s', (_, source) => {
    expect(() => generateShadcnRegistry([{name: 'flex.tsx', source}])).toThrow(
      'src/shadcn/ui/flex.tsx must be a summary comment'
    );
  });

  it('skips tests next to the component files', () => {
    const files = [
      {
        name: 'flex.tsx',
        source:
          "// A flexbox layout.\nexport {Flex, type FlexProps} from '@sentry/scraps/layout';\n",
      },
      {name: 'flex.spec.tsx', source: "it('renders', () => {});\n"},
    ];

    expect(generateShadcnRegistry(files).items.map(entry => entry.name)).toEqual([
      'scraps',
      'scraps/flex',
      'scraps/theme-provider',
    ]);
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
