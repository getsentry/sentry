import {baseTheme, themeVariables} from '@sentry/scraps/theme';

/**
 * Maps the variables that stock shadcn/ui components read, plus the Scraps
 * status colors that shadcn has no name for, to `--scraps-*` variables.
 */
function colors() {
  const {background, border, content, dataviz, focus} = themeVariables.tokens;
  const button = themeVariables.tokens.interactive.chonky.embossed;

  return {
    background: background.primary,
    foreground: content.primary,
    card: background.primary,
    'card-foreground': content.primary,
    popover: background.overlay,
    'popover-foreground': content.primary,
    primary: button.accent.background,
    'primary-foreground': button.accent.content,
    secondary: background.tertiary,
    'secondary-foreground': content.primary,
    muted: background.secondary,
    'muted-foreground': content.secondary,
    accent: background.tertiary,
    'accent-foreground': content.primary,
    destructive: button.danger.background,
    'destructive-foreground': button.danger.content,
    border: border.primary,
    input: border.primary,
    ring: focus.default,
    ...Object.fromEntries(
      dataviz.categorical[4].map((color, index) => [`chart-${index + 1}`, color])
    ),
    sidebar: background.secondary,
    'sidebar-foreground': content.primary,
    'sidebar-primary': button.accent.background,
    'sidebar-primary-foreground': button.accent.content,
    'sidebar-accent': background.tertiary,
    'sidebar-accent-foreground': content.primary,
    'sidebar-border': border.primary,
    'sidebar-ring': focus.default,
    success: button.success.background,
    'success-foreground': button.success.content,
    warning: button.warning.background,
    'warning-foreground': button.warning.content,
    promotion: button.promotion.background,
    'promotion-foreground': button.promotion.content,
  };
}

/**
 * Builds the shadcn registry in `static/packages/scraps/registry.json`, which
 * the repository's root `registry.json` includes. Its `scraps` item installs
 * `@sentry/scraps`, imports `theme.css`, and points shadcn's variables at the
 * `--scraps-*` variables, so `data-color-scheme` and `data-theme-dark` pick the
 * colors for shadcn and Scraps components alike.
 */
export function generateShadcnRegistry() {
  const shadcnColors = colors();
  const radii = Object.keys(baseTheme.radius).filter(
    name => name !== '0' && name !== 'full'
  );
  // shadcn writes `light` to `:root` and `dark` to `.dark`. Both get the same
  // references, so the `.dark` block from `shadcn init` doesn't override them.
  const cssVars = {radius: 'var(--scraps-radius-lg)', ...shadcnColors};

  const item = {
    name: 'scraps',
    type: 'registry:theme',
    title: 'Scraps',
    description:
      "Sentry's Scraps design tokens for shadcn/ui: colors, status colors, chart colors, radii, and fonts from @sentry/scraps/theme.css.",
    // 0.8.0 is the first release whose `theme.css` loads the fonts.
    dependencies: ['@sentry/scraps@>=0.8.0'],
    // shadcn writes this after `@import "tailwindcss"`, so without `layer(base)`
    // the `scraps` layers would sort above Tailwind's utilities and beat them.
    css: {'@import "@sentry/scraps/theme.css" layer(base)': {}},
    cssVars: {
      theme: {
        'font-sans': 'var(--scraps-font-family-sans)',
        'font-mono': 'var(--scraps-font-family-mono)',
        ...Object.fromEntries(
          radii.map(name => [`radius-${name}`, `var(--scraps-radius-${name})`])
        ),
        // Utilities read the Scraps variables directly, so a nested
        // `data-color-scheme` switches them too.
        ...Object.fromEntries(
          Object.entries(shadcnColors).map(([name, value]) => [`color-${name}`, value])
        ),
      },
      light: cssVars,
      dark: cssVars,
    },
    docs: 'Scraps colors follow data-color-scheme on <html>, not the .dark class. For dark mode, also add the scraps/theme-provider item, which replaces components/theme-provider.tsx and sets both.',
  };

  const themeProvider = {
    name: 'scraps/theme-provider',
    type: 'registry:component',
    title: 'Scraps Theme Provider',
    description:
      "Replaces the shadcn/ui Vite ThemeProvider with the same API. It wraps the app in ScrapsProvider and sets the .dark class, so Scraps colors and Tailwind's dark: variant switch together.",
    dependencies: ['@sentry/scraps@>=0.8.0', '@emotion/react@^11.14.0'],
    files: [
      {
        path: 'src/shadcn/ui/themeProvider.tsx',
        type: 'registry:component',
        // The path from shadcn's Vite dark mode guide, so its ModeToggle keeps
        // working.
        target: 'components/theme-provider.tsx',
      },
    ],
  };

  return {
    $schema: 'https://ui.shadcn.com/schema/registry.json',
    items: [item, ...COMPONENTS.map(uiItem), themeProvider] as const,
  };
}

/**
 * The Scraps components in the registry. Each one installs a re-export of the
 * component and its props type, which `shadcnUiFiles()` writes to
 * `src/shadcn/ui/`. Run `pnpm build:registry` after changing this list.
 */
const COMPONENTS = [
  {
    component: 'Backdrop',
    from: '@sentry/scraps/backdrop',
    summary: 'an animated scrim behind drawers and modals',
  },
  {
    component: 'Badge',
    from: '@sentry/scraps/badge',
    summary: 'a status label with a required color variant',
  },
  {
    component: 'Button',
    from: '@sentry/scraps/button',
    summary: 'a button with priorities, sizes, an icon, and a busy state',
  },
  {
    component: 'Chip',
    from: '@sentry/scraps/chip',
    summary: 'a property, operator, and value pill with an optional dismiss button',
  },
  {
    component: 'Container',
    from: '@sentry/scraps/layout',
    summary: 'a box with token-based padding, background, border, and radius',
  },
  {
    component: 'DescriptionList',
    from: '@sentry/scraps/descriptionList',
    summary: 'term and details pairs on a grid',
  },
  {
    component: 'EmptyState',
    from: '@sentry/scraps/emptyState',
    summary: 'a title, description, illustration, and action for empty views',
  },
  {
    component: 'Flex',
    from: '@sentry/scraps/layout',
    summary: 'a flexbox layout with token-based gaps and responsive props',
  },
  {
    component: 'Grid',
    from: '@sentry/scraps/layout',
    summary: 'a CSS grid layout with token-based gaps and responsive props',
  },
  {
    component: 'Hotkey',
    from: '@sentry/scraps/hotkey',
    summary: 'platform-aware keyboard shortcut labels',
  },
  {
    component: 'Image',
    from: '@sentry/scraps/image',
    summary: 'an img with aspect ratio, fit, and token-based radius',
  },
  {
    component: 'IndeterminateLoader',
    from: '@sentry/scraps/loader',
    summary: 'a labeled progress bar for work of unknown length',
  },
  {
    component: 'InlineCode',
    from: '@sentry/scraps/code/inlineCode',
    summary: 'an inline code fragment',
  },
  {component: 'Kbd', from: '@sentry/scraps/hotkey/kbd', summary: 'a single key cap'},
  {
    component: 'Prose',
    from: '@sentry/scraps/text',
    summary: 'typography and spacing for rich text',
  },
  {
    component: 'Quote',
    from: '@sentry/scraps/quote',
    summary: 'a blockquote with an optional attribution',
  },
  {
    component: 'Separator',
    from: '@sentry/scraps/separator',
    summary: 'a horizontal or vertical rule',
  },
  {
    component: 'Spinner',
    from: '@sentry/scraps/spinner',
    summary: 'a circular loading indicator',
  },
  {
    component: 'Stack',
    from: '@sentry/scraps/layout',
    summary: 'a vertical or horizontal stack with optional separators',
  },
  {
    component: 'StatusIndicator',
    from: '@sentry/scraps/statusIndicator',
    summary: 'a pulsing status dot',
  },
  {
    component: 'Surface',
    from: '@sentry/scraps/layout',
    summary: 'layered backgrounds and overlay elevation',
  },
] as const;

type Component = (typeof COMPONENTS)[number];

function uiFilePath({component}: Component) {
  return `src/shadcn/ui/${component.charAt(0).toLowerCase()}${component.slice(1)}.tsx`;
}

function uiItem(entry: Component) {
  const {component, summary} = entry;
  const name = component.replace(/(?<=.)[A-Z]/g, letter => `-${letter}`).toLowerCase();

  return {
    name: `scraps/${name}`,
    type: 'registry:ui',
    title: `Scraps ${component}`,
    description: `The ${component} component from Sentry's Scraps design system: ${summary}. Render it inside ScrapsProvider from @sentry/scraps/provider.`,
    // 0.9.0 is the first release that exports every component's props type.
    dependencies: ['@sentry/scraps@>=0.9.0', '@emotion/react@^11.14.0'],
    files: [
      {
        path: uiFilePath(entry),
        type: 'registry:ui',
        // Under `scraps/`, so it doesn't overwrite shadcn's own `ui/<name>.tsx`.
        target: `components/ui/scraps/${name}.tsx`,
      },
    ],
  };
}

/**
 * The files the registry items install, as paths relative to the package.
 * `scripts/buildRegistry.mjs` writes them, and the spec checks that the
 * committed files match.
 */
export function shadcnUiFiles() {
  return COMPONENTS.map(entry => ({
    path: uiFilePath(entry),
    content: `export {${entry.component}} from '${entry.from}';\nexport type {${entry.component}Props} from '${entry.from}';\n`,
  }));
}
