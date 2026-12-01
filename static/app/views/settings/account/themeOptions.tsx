import {t} from 'sentry/locale';
import type {User} from 'sentry/types/user';

export const THEME_OPTIONS: Array<{label: string; value: User['options']['theme']}> = [
  {value: 'light', label: t('Light')},
  {value: 'dark', label: t('Dark')},
  {value: 'system', label: t('Default to system')},
];

// Adding a dark theme is a new entry here and in the theme variant picker's schema.
export const DARK_VARIANTS: Array<{
  label: string;
  value: NonNullable<User['options']['themeVariantDark']>;
}> = [
  {value: 'default', label: t('Default')},
  {value: 'ash', label: t('Ash')},
  {value: 'midnight', label: t('Midnight')},
];
