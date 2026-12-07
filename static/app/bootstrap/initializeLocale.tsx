import * as Sentry from '@sentry/react';
import * as moment from 'moment-timezone';
import {createLoader, parseAsString} from 'nuqs';

import {DEFAULT_LOCALE_DATA, setLocale} from 'sentry/locale';
import type {Config} from 'sentry/types/system';
import type {Catalog} from 'sentry/utils/gettext';

const loadQuery = createLoader({lang: parseAsString});

// zh-cn => zh_CN
function toDjangoLocale(language: string) {
  const [lang, region] = language.split('-');
  return region ? `${lang}_${region.toUpperCase()}` : lang!;
}

async function loadCatalog(language: string): Promise<Catalog> {
  try {
    return await import(
      `sentry-locale/${toDjangoLocale(language)}/LC_MESSAGES/django.po`
    );
  } catch (error) {
    Sentry.withScope(scope => {
      scope.setLevel('warning');
      scope.setFingerprint(['sentry-locale-not-found']);
      scope.setExtra('locale', language);
      Sentry.captureException(error);
    });
    return DEFAULT_LOCALE_DATA;
  }
}

/**
 * Moment mostly ships bare language codes (`sv`, not `sv-se`), so fall back
 * to the base language when there is no regional file.
 *
 * Keep the `.js` extension: the build only registers `./<name>.js` keys for
 * moment locales (see rsbuild.config.ts).
 */
function loadMomentLocale(language: string): Promise<string | null> {
  const load = (name: string) => import(`moment/locale/${name}.js`).then(() => name);
  const base = language.split('-')[0]!;

  return load(language)
    .catch(() => (base === language ? null : load(base)))
    .catch(() => null);
}

/**
 * Initialize locale
 *
 * This *needs* to be initialized as early as possible (e.g. before `app/locale` is used),
 * otherwise the rest of the application will fail to load.
 *
 * Priority:
 *
 * - URL params (`?lang=en`)
 * - User configuration options
 * - User's system language code (from request)
 * - "en" as default
 */
export async function initializeLocale(config: Config) {
  const language =
    loadQuery(window.location.search).lang ||
    config.user?.options?.language ||
    config.languageCode ||
    'en';

  if (language === 'en') {
    setLocale(DEFAULT_LOCALE_DATA);
    return;
  }

  const [catalog, momentLocale] = await Promise.all([
    loadCatalog(language),
    loadMomentLocale(language),
  ]);

  try {
    setLocale(catalog);
  } catch (error) {
    // A broken catalog should not stop the app from loading in English
    Sentry.captureException(error);
  }
  if (momentLocale) {
    moment.locale(momentLocale);
  }
}
