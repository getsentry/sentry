import {Fragment, lazy, useEffect, useLayoutEffect, useRef} from 'react';
import {createPortal} from 'react-dom';
import createCache from '@emotion/cache';
import {CacheProvider, ThemeProvider} from '@emotion/react';
import {useStore} from 'zustand';

import {darkTheme, lightTheme} from '@sentry/scraps/theme';

import {printConsoleBanner} from 'sentry/bootstrap/printConsoleBanner';
import {NODE_ENV} from 'sentry/constants';
import {ConfigStore} from 'sentry/stores/configStore';
import {OrganizationStore} from 'sentry/stores/organizationStore';
import {GlobalStyles} from 'sentry/styles/global';
import {getThemeDark} from 'sentry/utils/getThemeDark';
import {loadThemeCss} from 'sentry/utils/loadThemeCss';

const SentryComponentInspector =
  NODE_ENV === 'development'
    ? lazy(() =>
        import('sentry/components/inspector').then(module => ({
          default: module.SentryComponentInspector,
        }))
      )
    : null;

type Props = {children: React.ReactNode};

// XXX(epurkhiser): We create our own emotion cache object to disable the
// stylis prefixer plugin. This plugin does NOT use browserlist to determine
// what needs prefixed, just applies ALL prefixes.
//
// In 2022 prefixes are almost ubiquitously unnecessary
const cache = createCache({key: 'app', stylisPlugins: []});
// Compat disables :nth-child warning
cache.compat = true;

/**
 * Wraps children with emotions ThemeProvider reactively set a theme.
 *
 * Also injects the sentry GlobalStyles .
 */
export function ThemeAndStyleProvider({children}: Props) {
  const colorMode = useStore(ConfigStore, state => state.theme);
  // theme.css resolves `system` itself, so pass the user's setting through unresolved.
  const colorScheme = useStore(
    ConfigStore,
    state => state.user?.options.theme ?? 'system'
  );

  // theme.css and data-color-scheme are only for theme variants organizations,
  // so everyone else keeps today's rendering.
  const hasThemeVariants = useStore(
    OrganizationStore,
    state => state.organization?.features.includes('theme-variants') ?? false
  );
  const organizationLoading = useStore(OrganizationStore, state => state.loading);

  useLayoutEffect(() => {
    if (hasThemeVariants) {
      document.documentElement.dataset.colorScheme = colorScheme;
    } else if (!organizationLoading) {
      // Django renders the attribute before React mounts, so keep it until the
      // organization says whether theme variants are enabled.
      delete document.documentElement.dataset.colorScheme;
    }
  }, [colorScheme, hasThemeVariants, organizationLoading]);

  useEffect(() => {
    if (hasThemeVariants) {
      // The global body rules wait for this marker, so base.css keeps the first paint.
      loadThemeCss().then(() => {
        document.documentElement.dataset.themeCss = '';
      });
    }
  }, [hasThemeVariants]);

  const themeVariantDark = useStore(
    ConfigStore,
    state => state.user?.options.themeVariantDark
  );
  // theme.css only reads `ash` and `midnight`; without the attribute it uses the default dark theme.
  const themeDark = getThemeDark(themeVariantDark, hasThemeVariants);

  useLayoutEffect(() => {
    if (themeDark) {
      document.documentElement.dataset.themeDark = themeDark;
    } else if (!organizationLoading) {
      // Like data-color-scheme, keep a rendered attribute until the organization loads.
      delete document.documentElement.dataset.themeDark;
    }
  }, [themeDark, organizationLoading]);

  const theme = colorMode === 'dark' ? darkTheme : lightTheme;

  const didPrintBanner = useRef(false);
  // oxlint-disable-next-line react/refs
  if (!didPrintBanner.current && NODE_ENV !== 'development' && NODE_ENV !== 'test') {
    didPrintBanner.current = true;
    printConsoleBanner(theme.tokens.content.accent, theme.font.family.mono);
  }

  return (
    <ThemeProvider theme={theme}>
      <GlobalStyles theme={theme} />
      <CacheProvider value={cache}>{children}</CacheProvider>
      {createPortal(
        <Fragment>
          <meta name="color-scheme" content={colorMode} />
          <meta name="theme-color" content={theme.tokens.background.primary} />
        </Fragment>,
        document.head
      )}
      {/* Only render the inspector in development */}
      {NODE_ENV === 'development' && SentryComponentInspector ? (
        <SentryComponentInspector />
      ) : null}
    </ThemeProvider>
  );
}
