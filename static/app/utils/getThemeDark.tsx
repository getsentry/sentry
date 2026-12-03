import type {User} from 'sentry/types/user';

type ThemeVariantDark = User['options']['themeVariantDark'];

/**
 * The dark palette to set as `data-theme-dark` on <html>, or undefined for the
 * default dark theme. The server renders the same rule in client_config.py.
 */
export function getThemeDark(
  themeVariantDark: ThemeVariantDark,
  hasThemeVariants: boolean
): Exclude<NonNullable<ThemeVariantDark>, 'default'> | undefined {
  if (!hasThemeVariants || themeVariantDark === 'default') {
    return undefined;
  }
  return themeVariantDark;
}
