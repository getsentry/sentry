import {I18nProvider} from '@react-aria/i18n';

import {getLocaleSnapshot} from 'sentry/locale';

/**
 * Sentry's language doesn't say how people write dates: most people outside of the US use
 * it in English, but not with the month first. Combine it with the region of the browser,
 * which also decides the first day of the week.
 */
function getPickerLocale() {
  try {
    const language = new Intl.Locale(getLocaleSnapshot().locale.replaceAll('_', '-'));
    if (language.region) {
      return language.toString();
    }
    const {region} = new Intl.Locale(navigator.language).maximize();
    return new Intl.Locale(language, {region}).toString();
  } catch {
    // Either of them can be malformed. React Aria falls back to the browser's locale.
    return null;
  }
}

export function PickerLocaleProvider({children}: {children: React.ReactNode}) {
  const locale = getPickerLocale();
  return locale ? <I18nProvider locale={locale}>{children}</I18nProvider> : children;
}
