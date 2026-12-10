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
 *
 * Every file in `src/shadcn/ui/` except tests, passed in as `uiFiles`, becomes
 * a component item.
 */
export function generateShadcnRegistry(uiFiles: UiFile[]) {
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
        path: 'src/shadcn/themeProvider.tsx',
        type: 'registry:component',
        // The path from shadcn's Vite dark mode guide, so its ModeToggle keeps
        // working.
        target: 'components/theme-provider.tsx',
      },
    ],
  };

  return {
    $schema: 'https://ui.shadcn.com/schema/registry.json',
    items: [
      item,
      ...uiFiles.filter(({name}) => !name.includes('.spec.')).map(componentItem),
      themeProvider,
    ] as const,
  };
}

interface UiFile {
  /** The file name in `src/shadcn/ui/`. */
  name: string;
  source: string;
}

/**
 * A summary comment, then one export of the component and its props type. The
 * whitespace allows for oxfmt wrapping a long export.
 */
const COMPONENT_FILE =
  /^\/\/ (?<summary>.+\.)\nexport \{\s*(?<component>\w+),\s*type \k<component>Props,?\s*\} from '@sentry\/scraps\/[\w/]+';\n$/;

function componentItem({name, source}: UiFile) {
  const {summary, component} = source.match(COMPONENT_FILE)?.groups ?? {};
  if (!summary || !component) {
    throw new Error(
      `src/shadcn/ui/${name} must be a summary comment ending in a period and an export of a Scraps component and its props type.`
    );
  }
  const itemName = component
    .replace(/(?<=.)[A-Z]/g, letter => `-${letter}`)
    .toLowerCase();

  return {
    name: `scraps/${itemName}`,
    type: 'registry:ui',
    title: `Scraps ${component}`,
    description: `The ${component} component from Sentry's Scraps design system. ${summary} Render it inside ScrapsProvider from @sentry/scraps/provider.`,
    // 0.9.0 is the first release that exports every component's props type.
    dependencies: ['@sentry/scraps@>=0.9.0', '@emotion/react@^11.14.0'],
    files: [
      {
        path: `src/shadcn/ui/${name}`,
        type: 'registry:ui',
        // Under `scraps/`, so it doesn't overwrite shadcn's own `ui/<name>.tsx`.
        target: `components/ui/scraps/${itemName}.tsx`,
      },
    ],
  };
}
