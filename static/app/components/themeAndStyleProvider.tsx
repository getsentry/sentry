import {
  Fragment,
  lazy,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import {createPortal} from 'react-dom';
import createCache from '@emotion/cache';
import {CacheProvider, ThemeProvider} from '@emotion/react';
import {useStore} from 'zustand';

import {
  darkTheme,
  darkVariableTheme,
  lightTheme,
  lightVariableTheme,
  resolveTheme,
  type Theme,
} from '@sentry/scraps/theme';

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

function getTheme(
  colorMode: 'light' | 'dark',
  withThemeVariables: boolean,
  themeDark: Theme['themeDark']
): Theme {
  if (!withThemeVariables) {
    return colorMode === 'dark' ? darkTheme : lightTheme;
  }
  const theme = colorMode === 'light' ? lightVariableTheme : darkVariableTheme;
  // theme.css already applies the variant; resolveTheme and useInvertedTheme read
  // themeDark for literals, so light themes carry it too.
  return themeDark ? {...theme, themeDark} : theme;
}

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

  // The stylesheet stays in the document once it loads.
  const [themeCssLoaded, setThemeCssLoaded] = useState(false);

  useEffect(() => {
    if (!hasThemeVariants) {
      return;
    }
    let active = true;
    loadThemeCss().then(() => {
      if (active) {
        setThemeCssLoaded(true);
      }
    });
    return () => {
      active = false;
    };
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

  // Tokens read the theme.css variables only once they exist, so no frame renders
  // an unresolved var(). Everyone else keeps the literal theme objects.
  const withThemeVariables = hasThemeVariants && themeCssLoaded;
  const theme = useMemo(
    () => getTheme(colorMode, withThemeVariables, themeDark),
    [colorMode, withThemeVariables, themeDark]
  );
  // The meta tag and the console banner need colors outside CSS.
  const resolvedTheme = resolveTheme(theme);

  const didPrintBanner = useRef(false);
  // oxlint-disable-next-line react/refs
  if (!didPrintBanner.current && NODE_ENV !== 'development' && NODE_ENV !== 'test') {
    didPrintBanner.current = true;
    printConsoleBanner(
      resolvedTheme.tokens.content.accent,
      resolvedTheme.font.family.mono
    );
  }

  return (
    <ThemeProvider theme={theme}>
      <GlobalStyles theme={theme} />
      <CacheProvider value={cache}>{children}</CacheProvider>
      {createPortal(
        <Fragment>
          {/* Firefox can resolve prefers-color-scheme from this tag, so naming one scheme
          for `system` would override the OS setting that useColorscheme reads. */}
          <meta
            name="color-scheme"
            content={colorScheme === 'system' ? 'light dark' : colorMode}
          />
          <meta name="theme-color" content={resolvedTheme.tokens.background.primary} />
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
