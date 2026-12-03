import {baseTheme, themeVariables} from '@sentry/scraps/theme';

/**
 * Maps the variables that stock shadcn/ui components read, plus the Scraps
 * status colors that shadcn has no name for, to `--scraps-*` variables.
 */
function colors() {
  const {background, border, content, dataviz, focus} = themeVariables.tokens;
  // Plain palette colors, not the Scraps button tokens, so shadcn components
  // keep their own look. A translucent neutral border reads like shadcn's
  // default; `border.primary` is near black in dark mode and looks heavy.
  const subtleBorder = border.transparent.neutral.muted;

  return {
    background: background.primary,
    foreground: content.primary,
    card: background.primary,
    'card-foreground': content.primary,
    popover: background.overlay,
    'popover-foreground': content.primary,
    primary: background.accent.vibrant,
    'primary-foreground': content.onVibrant.light,
    secondary: background.tertiary,
    'secondary-foreground': content.primary,
    muted: background.secondary,
    'muted-foreground': content.secondary,
    accent: background.tertiary,
    'accent-foreground': content.primary,
    destructive: background.danger.vibrant,
    'destructive-foreground': content.onVibrant.light,
    border: subtleBorder,
    input: subtleBorder,
    ring: focus.default,
    ...Object.fromEntries(
      dataviz.categorical[4].map((color, index) => [`chart-${index + 1}`, color])
    ),
    sidebar: background.secondary,
    'sidebar-foreground': content.primary,
    'sidebar-primary': background.accent.vibrant,
    'sidebar-primary-foreground': content.onVibrant.light,
    'sidebar-accent': background.tertiary,
    'sidebar-accent-foreground': content.primary,
    'sidebar-border': subtleBorder,
    'sidebar-ring': focus.default,
    success: background.success.vibrant,
    'success-foreground': content.onVibrant.dark,
    warning: background.warning.vibrant,
    'warning-foreground': content.onVibrant.dark,
    promotion: background.promotion.vibrant,
    'promotion-foreground': content.onVibrant.dark,
  };
}

/**
 * Builds the shadcn registry in `static/packages/scraps/registry.json`, which
 * the repository's root `registry.json` includes. Its `scraps` item installs
 * `@sentry/scraps`, imports its fonts and variables, and points shadcn's variables at the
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
      "Sentry's Scraps design tokens for shadcn/ui: colors, status colors, chart colors, radii, and fonts from @sentry/scraps.",
    // 0.8.0 is the first release that ships `fonts.css`.
    dependencies: ['@sentry/scraps@>=0.8.0'],
    // shadcn writes this after `@import "tailwindcss"`, so without `layer(base)`
    // the `scraps` layers would sort above Tailwind's utilities and beat them.
    // Tokens only: not `theme.css`, whose reset would override shadcn's base
    // typography.
    css: {
      '@import "@sentry/scraps/fonts.css" layer(base)': {},
      '@import "@sentry/scraps/variables.css" layer(base)': {},
    },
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
    items: [item, button, themeProvider] as const,
  };
}
