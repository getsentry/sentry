import {useMemo, type ReactNode} from 'react';

import {DateTimeProvider, type DateTimePreferences} from '@sentry/scraps/dateTime';
import {GlobalDrawer} from '@sentry/scraps/drawer';
import {LinkBehaviorContextProvider, type LinkBehavior} from '@sentry/scraps/link';
import {GlobalModal} from '@sentry/scraps/modal';
import {
  OverlayContextProvider,
  useOverlayContext,
  type OverlayLocation,
} from '@sentry/scraps/overlayContext';
import {
  PaginationBehaviorContextProvider,
  type CursorHandler,
} from '@sentry/scraps/pagination';
import type {ThemeScopeProps} from '@sentry/scraps/theme';
import {ToastProvider} from '@sentry/scraps/toast';

import {RootThemeScope} from '../theme/themeScope';

export interface ScrapsProviderProps extends Omit<ThemeScopeProps, 'children'> {
  children: ReactNode;
  /**
   * Timezone and clock for `DateTime` and the date formatting hooks.
   */
  dateTime?: Partial<DateTimePreferences>;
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
  link,
  location,
  onCursor,
}: ScrapsProviderProps) {
  return (
    <RootThemeScope colorScheme={colorScheme} dark={dark} light={light}>
      <DateTimeProvider value={dateTime ?? NO_PREFERENCES}>
        <LinkBehaviorContextProvider value={link ?? null}>
          <PaginationBehaviorContextProvider value={onCursor}>
            <LocationProvider location={location}>
              <ToastProvider>
                <GlobalDrawer>
                  {children}
                  <GlobalModal />
                </GlobalDrawer>
              </ToastProvider>
            </LocationProvider>
          </PaginationBehaviorContextProvider>
        </LinkBehaviorContextProvider>
      </DateTimeProvider>
    </RootThemeScope>
  );
}

const NO_PREFERENCES: Partial<DateTimePreferences> = {};

function LocationProvider({
  location,
  children,
}: {
  children: ReactNode;
  location: OverlayLocation | undefined;
}) {
  const parent = useOverlayContext();
  const value = useMemo(
    () => (location ? {...parent, location} : parent),
    [parent, location]
  );
  return <OverlayContextProvider value={value}>{children}</OverlayContextProvider>;
}
