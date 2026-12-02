import {darkTheme} from './dark';
import {lightTheme} from './light';

type LiteralTheme = typeof lightTheme | typeof darkTheme;

/**
 * Maps Scraps tokens to the CSS variables that stock shadcn/ui components read,
 * plus the Scraps status colors that shadcn has no name for.
 */
function colors({tokens}: LiteralTheme) {
  const {background, border, content, dataviz, focus} = tokens;
  const button = tokens.interactive.chonky.embossed;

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
 * the repository's root `registry.json` includes. Its `scraps` item is a
 * `registry:theme`, so `shadcn add getsentry/sentry/scraps` merges the tokens
 * into the consumer's stylesheet: light values into `:root` and dark values
 * into `.dark`.
 */
export function shadcnRegistry() {
  const light = colors(lightTheme);
  const {radius, font} = lightTheme;

  const item = {
    name: 'scraps',
    type: 'registry:theme',
    title: 'Scraps',
    description:
      "Sentry's Scraps design tokens for shadcn/ui: colors, status colors, chart colors, radii, and fonts, in light and dark.",
    cssVars: {
      theme: {
        'font-sans': font.family.sans,
        'font-mono': font.family.mono,
        ...Object.fromEntries(
          Object.entries(radius)
            .filter(([name]) => name !== '0' && name !== 'full')
            .map(([name, value]) => [`radius-${name}`, value])
        ),
        ...Object.fromEntries(
          Object.keys(light).map(name => [`color-${name}`, `var(--${name})`])
        ),
      },
      light: {radius: radius.lg, ...light},
      dark: colors(darkTheme),
    },
  };

  return {$schema: 'https://ui.shadcn.com/schema/registry.json', items: [item]};
}
