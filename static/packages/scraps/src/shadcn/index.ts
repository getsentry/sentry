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
    // shadcn uses `destructive` as text too (`text-destructive`, form errors,
    // destructive menu items), and dims it for dark buttons, so it needs the
    // text token: the danger fill is under 4.5:1 as text on dark surfaces.
    destructive: content.danger,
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
  // Tailwind reads breakpoints in media queries, where `var()` doesn't work, so
  // these are the values. `2xs` is 0px, which no breakpoint needs.
  const breakpoints = Object.entries(baseTheme.breakpoints).filter(
    ([, value]) => value !== '0px'
  );

  const item = {
    name: 'scraps',
    type: 'registry:theme',
    title: 'Scraps',
    description:
      "Sentry's Scraps design tokens for shadcn/ui: colors, status colors, chart colors, radii, breakpoints, and fonts from @sentry/scraps/theme.css.",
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
        ...Object.fromEntries(
          breakpoints.map(([name, value]) => [`breakpoint-${name}`, value])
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

  const button = {
    name: 'scraps/button',
    type: 'registry:ui',
    title: 'Scraps Button',
    description:
      "The Button from Sentry's Scraps design system. Render it inside ScrapsProvider from @sentry/scraps/provider.",
    dependencies: ['@sentry/scraps@>=0.7.0', '@emotion/react@^11.14.0'],
    files: [
      {
        path: 'src/shadcn/ui/button.tsx',
        type: 'registry:ui',
        // Without a target it would overwrite shadcn's own `ui/button.tsx`.
        target: 'components/ui/scraps/button.tsx',
      },
    ],
  };

  return {
    $schema: 'https://ui.shadcn.com/schema/registry.json',
    items: [item, button, ...COMPONENTS.map(uiItem), themeProvider] as const,
  };
}

/**
 * Components that install as a re-export from `src/shadcn/ui/<file>.tsx`, as
 * `[component, file, what it adds]`.
 */
const COMPONENTS = [
  ['Backdrop', 'backdrop', 'an animated scrim behind drawers and modals'],
  ['Badge', 'badge', 'a status label with a required color variant'],
  [
    'Chip',
    'chip',
    'a property, operator, and value pill with an optional dismiss button',
  ],
  [
    'Container',
    'container',
    'a box with token-based padding, background, border, and radius',
  ],
  ['DescriptionList', 'descriptionList', 'term and details pairs on a grid'],
  [
    'EmptyState',
    'emptyState',
    'a title, description, illustration, and action for empty views',
  ],
  ['Flex', 'flex', 'a flexbox layout with token-based gaps and responsive props'],
  ['Grid', 'grid', 'a CSS grid layout with token-based gaps and responsive props'],
  [
    'Heading',
    'heading',
    'a semantic h1 to h6 heading with a default size for each level',
  ],
  ['Hotkey', 'hotkey', 'platform-aware keyboard shortcut labels'],
  ['Image', 'image', 'an img with aspect ratio, fit, and token-based radius'],
  [
    'IndeterminateLoader',
    'indeterminateLoader',
    'a labeled progress bar for work of unknown length',
  ],
  ['InlineCode', 'inlineCode', 'an inline code fragment'],
  ['Kbd', 'kbd', 'a single key cap'],
  ['Prose', 'prose', 'typography and spacing for rich text'],
  ['Quote', 'quote', 'a blockquote with an optional attribution'],
  ['Separator', 'separator', 'a horizontal or vertical rule'],
  ['Spinner', 'spinner', 'a circular loading indicator'],
  ['Stack', 'stack', 'a vertical or horizontal stack with optional separators'],
  ['StatusIndicator', 'statusIndicator', 'a pulsing status dot'],
  ['Surface', 'surface', 'layered backgrounds and overlay elevation'],
  [
    'Text',
    'text',
    'body text with token-based sizes, color variants, and responsive typography props',
  ],
] as const;

function uiItem([component, file, summary]: (typeof COMPONENTS)[number]) {
  const name = file.replace(/[A-Z]/g, letter => `-${letter.toLowerCase()}`);

  return {
    name: `scraps/${name}`,
    type: 'registry:ui',
    title: `Scraps ${component}`,
    description: `The ${component} component from Sentry's Scraps design system: ${summary}. Render it inside ScrapsProvider from @sentry/scraps/provider.`,
    dependencies: ['@sentry/scraps@>=0.8.0', '@emotion/react@^11.14.0'],
    files: [
      {
        path: `src/shadcn/ui/${file}.tsx`,
        type: 'registry:ui',
        target: `components/ui/scraps/${name}.tsx`,
      },
    ],
  };
}
