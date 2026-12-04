import {baseTheme, themeVariables} from '@sentry/scraps/theme';

const DESTRUCTIVE_BUTTON_FILL = '--shadcn-destructive-button-fill';

/**
 * Maps the variables that stock shadcn/ui components read, plus the Scraps
 * status colors that shadcn has no name for, to `--scraps-*` variables.
 */
function colors() {
  const {background, border, content, dataviz, focus, graphics} = themeVariables.tokens;
  const button = themeVariables.tokens.interactive.chonky.embossed;
  const accent = themeVariables.tokens.interactive.transparent.accent;
  const [chart1, , chart3, chart4, chart5] = dataviz.categorical[4];

  return {
    background: background.secondary,
    foreground: content.primary,
    card: background.primary,
    'card-foreground': content.primary,
    popover: background.overlay,
    'popover-foreground': content.primary,
    primary: content.accent,
    'primary-foreground': background.primary,
    secondary: background.transparent.neutral.muted,
    'secondary-foreground': content.primary,
    muted: background.secondary,
    'muted-foreground': content.secondary,
    accent: accent.background.hover,
    'accent-foreground': content.primary,
    destructive: `var(${DESTRUCTIVE_BUTTON_FILL}, ${content.danger})`,
    'destructive-foreground': button.danger.content,
    border: border.transparent.neutral.muted,
    input: border.transparent.neutral.muted,
    ring: focus.default,
    'chart-1': chart1,
    'chart-2': graphics.success.vibrant,
    'chart-3': chart3,
    'chart-4': chart4,
    'chart-5': chart5,
    sidebar: background.primary,
    'sidebar-foreground': content.primary,
    'sidebar-primary': content.accent,
    'sidebar-primary-foreground': background.primary,
    'sidebar-accent': accent.background.hover,
    'sidebar-accent-foreground': content.primary,
    'sidebar-border': border.transparent.neutral.muted,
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
 * `@sentry/scraps`, imports its fonts and variables, and maps shadcn's tokens
 * to `--scraps-*` variables.
 */
export function generateShadcnRegistry() {
  const shadcnColors = colors();
  const {content, interactive} = themeVariables.tokens;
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
      "Sentry's Scraps design tokens for shadcn/ui: colors, status colors, chart colors, radii, breakpoints, and bundled fonts.",
    dependencies: ['@sentry/scraps@>=0.9.0'],
    css: {
      '@import "@sentry/scraps/fonts.css" layer(base)': {},
      '@import "@sentry/scraps/variables.css" layer(base)': {},
      '@layer base': {
        // Stock destructive buttons use white labels while error text uses the danger content token.
        ':where([data-slot="button"][data-variant="destructive"])': {
          [DESTRUCTIVE_BUTTON_FILL]: `color-mix(in srgb, ${interactive.chonky.embossed.danger.background} 80%, ${content.onVibrant.dark})`,
        },
      },
    },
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
    docs: 'For a dark-only site, set class="dark" and data-color-scheme="dark" on <html>. For theme switching in Vite, add the scraps/theme-provider item.',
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
