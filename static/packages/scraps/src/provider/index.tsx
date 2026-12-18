import {useContext, useMemo, type ReactNode} from 'react';

import {DateTimeProvider, type DateTimePreferences} from '@sentry/scraps/dateTime';
import {DiagnosticsContextProvider, type Diagnostics} from '@sentry/scraps/diagnostics';
import {GlobalDrawer} from '@sentry/scraps/drawer';
import {
  FormErrorContextProvider,
  useFormErrorMapper,
  type FormErrorMapper,
} from '@sentry/scraps/form/formErrorContext';
import {LinkBehaviorContextProvider, type LinkBehavior} from '@sentry/scraps/link';
import {GlobalModal} from '@sentry/scraps/modal';
import {
  OverlayContextProvider,
  useOverlayContext,
  type OverlayContextValue,
  type OverlayLocation,
} from '@sentry/scraps/overlayContext';
import {
  PaginationBehaviorContextProvider,
  type CursorHandler,
} from '@sentry/scraps/pagination';
import type {ThemeScopeProps} from '@sentry/scraps/theme';
import {ToastProvider} from '@sentry/scraps/toast';
import {
  TranslationContextProvider,
  type TranslationContextValue,
} from '@sentry/scraps/translation';

import {useDiagnostics} from '../diagnostics/context';
import {RootThemeScope} from '../theme/themeScope';
import {TranslationContext} from '../translation/translationContext';

export interface ScrapsProviderProps extends Omit<ThemeScopeProps, 'children'> {
  children: ReactNode;
  /**
   * Timezone and clock for `DateTime` and the date formatting hooks.
   */
  dateTime?: Partial<DateTimePreferences>;
  /**
   * Reports errors and logs from Scraps components, for example `@sentry/react`.
   * Defaults to doing nothing.
   */
  diagnostics?: Diagnostics;
  /**
   * Turns an error from a form submission into field errors or a message.
   */
  formError?: FormErrorMapper;
  /**
   * Set `modal` or `drawer` to `false` to mount `GlobalModal` or `GlobalDrawer`
   * yourself, below providers that modal and drawer content reads.
   */
  hosts?: {drawer?: boolean; modal?: boolean};
  /**
   * Renders `Link` and `Tabs` destinations through your router, for example
   * `{component: RouterLink, behavior: props => props}`. Defaults to `<a href>`.
   */
  link?: LinkBehavior;
  /**
   * The current route. Drawers close when its pathname changes.
   */
  location?: OverlayLocation;
  /**
   * Default handler for `Pagination` cursor changes, usually a URL update.
   * Without it, `Pagination` buttons need their own `onCursor`.
   */
  onCursor?: CursorHandler;
  /**
   * Offsets below your app's header, error boundaries for modal and drawer
   * content, and where drawers store their width.
   */
  overlay?: Omit<OverlayContextValue, 'location'>;
  /**
   * Set to `false` when your app provides the Emotion theme and the `<html>`
   * theme attributes itself. `colorScheme`, `dark`, and `light` then do nothing.
   */
  theme?: boolean;
  /**
   * The `t` and `tct` functions for the strings Scraps components render.
   * Defaults to English.
   */
  translation?: TranslationContextValue;
}

/**
 * Sets up everything Scraps components need: the theme (on `<html>`), and the
 * hosts that `openModal()`, `openConfirmModal()`, `toast()`, and `useDrawer()`
 * render into. Router props are optional. Import `@sentry/scraps/theme.css`
 * once in your stylesheet. Use `ThemeScope` for subtrees with another scheme.
 */
export function ScrapsProvider({
  children,
  colorScheme,
  dark,
  light,
  dateTime,
  diagnostics,
  formError,
  hosts,
  link,
  location,
  onCursor,
  overlay,
  theme = true,
  translation,
}: ScrapsProviderProps) {
  const parentDiagnostics = useDiagnostics();
  const parentFormError = useFormErrorMapper();
  const parentTranslation = useContext(TranslationContext);

  const content = (
    <DiagnosticsContextProvider value={diagnostics ?? parentDiagnostics}>
      <TranslationContextProvider value={translation ?? parentTranslation}>
        <FormErrorContextProvider value={formError ?? parentFormError}>
          <DateTimeProvider value={dateTime ?? NO_PREFERENCES}>
            <LinkBehaviorContextProvider value={link ?? null}>
              <PaginationBehaviorContextProvider value={onCursor}>
                <OverlayProvider location={location} overlay={overlay}>
                  <ToastProvider>
                    <DrawerHost enabled={hosts?.drawer ?? true}>
                      {children}
                      {hosts?.modal === false ? null : <GlobalModal />}
                    </DrawerHost>
                  </ToastProvider>
                </OverlayProvider>
              </PaginationBehaviorContextProvider>
            </LinkBehaviorContextProvider>
          </DateTimeProvider>
        </FormErrorContextProvider>
      </TranslationContextProvider>
    </DiagnosticsContextProvider>
  );

  if (!theme) {
    return content;
  }
  return (
    <RootThemeScope colorScheme={colorScheme} dark={dark} light={light}>
      {content}
    </RootThemeScope>
  );
}

const NO_PREFERENCES: Partial<DateTimePreferences> = {};

function DrawerHost({children, enabled}: {children: ReactNode; enabled: boolean}) {
  return enabled ? <GlobalDrawer>{children}</GlobalDrawer> : children;
}

function OverlayProvider({
  location,
  overlay,
  children,
}: {
  children: ReactNode;
  location: OverlayLocation | undefined;
  overlay: Omit<OverlayContextValue, 'location'> | undefined;
}) {
  const parent = useOverlayContext();
  const value = useMemo(() => {
    if (!location && !overlay) {
      return parent;
    }
    return {...parent, ...overlay, location: location ?? parent.location};
  }, [parent, location, overlay]);
  return <OverlayContextProvider value={value}>{children}</OverlayContextProvider>;
}
