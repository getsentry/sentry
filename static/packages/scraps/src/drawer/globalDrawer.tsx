import type * as React from 'react';
import {
  createContext,
  lazy,
  Suspense,
  useCallback,
  useContext,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
} from 'react';
import {AnimatePresence} from 'motion/react';

import type {Backdrop} from '@sentry/scraps/backdrop';
import {useOverlayContext, type OverlayLocation} from '@sentry/scraps/overlayContext';

import {useHotkeys} from '../hotkey/useHotkeys';
import {warnMissingOverlayHost} from '../overlayHosts';

import type {DrawerPanel} from './components';

interface DrawerParts {
  Backdrop: React.ComponentType<React.ComponentProps<typeof Backdrop>>;
  DrawerPanel: React.ComponentType<React.ComponentProps<typeof DrawerPanel>>;
}

const lazyDrawerParts: DrawerParts = {
  Backdrop: lazy(() =>
    import('@sentry/scraps/backdrop').then(module => ({default: module.Backdrop}))
  ),
  DrawerPanel: lazy(() =>
    import('./components').then(module => ({default: module.DrawerPanel}))
  ),
};

let registeredDrawerParts: DrawerParts | undefined;

export function registerDrawerParts(parts: DrawerParts) {
  registeredDrawerParts = parts;
}

export interface DrawerOptions {
  /**
   * Accessbility label for the drawer
   */
  ariaLabel: string;
  /**
   * Key to identify the drawer and enable persistence of the drawer width
   */
  drawerKey?: string;
  /**
   * Custom max width for the drawer, as any CSS length. Applies on top of the
   * default percentage ceiling rather than replacing it.
   */
  drawerMaxWidth?: string;
  /**
   * Custom width for the drawer
   */
  drawerWidth?: string;
  /**
   * Controls scroll locking, click-outside close, and location-change close behavior.
   * - 'blocking' (default): scroll locked, click outside closes, location change closes
   * - 'passive': scroll not locked, click outside does NOT close, location change does NOT close
   */
  mode?: 'blocking' | 'passive';
  /**
   * Callback for when the drawer closes
   */
  onClose?: () => void;
  /**
   * Callback for when the drawer opens
   */
  onOpen?: () => void;
  /**
   * If true (default), allows the drawer to be resized - requires `drawerKey`
   * to be defined
   */
  resizable?: boolean;
  /**
   * Called with the backdrop when the user clicks it. Return `false` to keep the
   * drawer open. Only applies in 'blocking' mode.
   */
  shouldCloseOnInteractOutside?: (interactedElement: Element) => boolean;
  /**
   * Callback to determine whether the drawer should close when the location changes.
   * Defaults to closing in 'blocking' mode, staying open in 'passive' mode.
   */
  shouldCloseOnLocationChange?: (nextLocation: OverlayLocation) => boolean;
}

interface DrawerRenderProps {
  /**
   * Close the drawer
   */
  closeDrawer: () => void;
}

type DrawerRenderer = (renderProps: DrawerRenderProps) => React.ReactNode;

export interface DrawerConfig {
  options: DrawerOptions;
  renderer: DrawerRenderer | null;
}

interface StoredDrawerConfig extends DrawerConfig {
  callerId: string;
  parts: DrawerParts;
}

interface DrawerPlacement {
  minWidth: number;
  topOffset: number;
}

interface DrawerContextType {
  activeDrawerId: string | null;
  closeDrawer: () => void;
  openDrawer: (
    renderer: DrawerConfig['renderer'],
    options: DrawerConfig['options'],
    callerId: string
  ) => void;
  panelRef: React.RefObject<HTMLDivElement | null>;
  setPlacement: (placement: DrawerPlacement | null) => void;
}

const DrawerContext = createContext<DrawerContextType>({
  openDrawer: () => warnMissingOverlayHost('GlobalDrawer', 'useDrawer().openDrawer()'),
  activeDrawerId: null,
  closeDrawer: () => {},
  panelRef: {current: null},
  setPlacement: () => {},
});

export interface GlobalDrawerProps {
  children: React.ReactNode;
}

function DrawerBoundary({children}: React.PropsWithChildren) {
  return children;
}

export function GlobalDrawer({children}: GlobalDrawerProps) {
  const {drawer, location} = useOverlayContext();
  const Boundary = drawer?.boundaryComponent ?? DrawerBoundary;
  const [currentDrawerConfig, overwriteDrawerConfig] = useState<
    StoredDrawerConfig | undefined
  >();
  // Used to avoid adding `currentDrawerConfig` as a dependency to the below
  // `useLayoutEffect`. It's only used as a callback when `location` changes.
  const currentDrawerConfigRef = useRef(currentDrawerConfig);
  const [placement, setPlacement] = useState<DrawerPlacement | null>(null);

  // If no config is set, the global drawer is closed.
  const isDrawerOpen = !!currentDrawerConfig;
  const activeDrawerId = currentDrawerConfig?.callerId ?? null;
  const openDrawer = useCallback<DrawerContextType['openDrawer']>(
    (renderer, options, callerId) => {
      overwriteDrawerConfig({
        renderer,
        options,
        callerId,
        parts: registeredDrawerParts ?? lazyDrawerParts,
      });
      options.onOpen?.();
    },
    []
  );
  const closeDrawer = useCallback<DrawerContextType['closeDrawer']>(() => {
    overwriteDrawerConfig(undefined);
  }, []);

  const handleClose = useCallback(() => {
    currentDrawerConfig?.options?.onClose?.();
    closeDrawer();
  }, [currentDrawerConfig, closeDrawer]);

  useEffect(() => {
    currentDrawerConfigRef.current = currentDrawerConfig;
  }, [currentDrawerConfig]);

  // Close the drawer when the browser history changes.
  useLayoutEffect(
    () => {
      if (
        // No need to close drawer if it is not open
        location !== undefined &&
        currentDrawerConfigRef.current !== undefined &&
        // Otherwise, when the location changes, check callback or default based on mode
        (currentDrawerConfigRef.current.options?.shouldCloseOnLocationChange?.(
          location
        ) ??
          currentDrawerConfigRef.current.options?.mode !== 'passive')
      ) {
        // Call `closeDrawer` without invoking `onClose` callback, since those callbacks often update the URL
        closeDrawer();
      }
    },
    // Ignoring changes to currentDrawerConfig and currentDrawerConfig?.options
    // to prevent closing the drawer when it opens.
    [closeDrawer, location]
  );

  const panelRef = useRef<HTMLDivElement>(null);

  // Blocking drawers close on Escape through useModalOverlay.
  useHotkeys([
    {
      hotkey: 'Escape',
      options: {enabled: currentDrawerConfig?.options.mode === 'passive'},
      callback: () => {
        handleClose();
      },
    },
  ]);

  const renderedChild = currentDrawerConfig?.renderer
    ? currentDrawerConfig.renderer({closeDrawer: handleClose})
    : null;

  return (
    <DrawerContext
      value={{closeDrawer, activeDrawerId, openDrawer, panelRef, setPlacement}}
    >
      <Boundary>
        <AnimatePresence>
          {isDrawerOpen && currentDrawerConfig.options.mode !== 'passive' ? (
            <Suspense key="backdrop" fallback={null}>
              <currentDrawerConfig.parts.Backdrop
                zIndex="drawer"
                data-drawer-backdrop=""
              />
            </Suspense>
          ) : null}
          {isDrawerOpen && (
            <Suspense key="panel" fallback={null}>
              <currentDrawerConfig.parts.DrawerPanel
                ariaLabel={currentDrawerConfig.options.ariaLabel}
                onClose={handleClose}
                ref={panelRef}
                mode={currentDrawerConfig.options.mode ?? 'blocking'}
                minPanelWidth={placement?.minWidth}
                topOffset={placement?.topOffset}
                drawerWidth={currentDrawerConfig?.options?.drawerWidth}
                drawerMaxWidth={currentDrawerConfig?.options?.drawerMaxWidth}
                drawerKey={currentDrawerConfig?.options?.drawerKey}
                resizable={currentDrawerConfig?.options?.resizable}
                shouldCloseOnInteractOutside={
                  currentDrawerConfig.options.shouldCloseOnInteractOutside
                }
              >
                {renderedChild}
              </currentDrawerConfig.parts.DrawerPanel>
            </Suspense>
          )}
        </AnimatePresence>
      </Boundary>
      {children}
    </DrawerContext>
  );
}

/**
 * Returns helper functions to control the slide out drawer above the page content. For example:
 * ```
 * const {openDrawer, closeDrawer} = useDrawer()
 * ```
 *
 * The `openDrawer` function accepts a renderer, and options. By default (`mode: 'blocking'`),
 * the drawer locks scroll, closes on outside clicks, closes on location changes, and closes
 * on 'Escape'. Use `mode: 'passive'` to opt out of scroll locking, outside-click close, and
 * location-change close — useful for drawers that coexist with page interaction.
 *
 * The `closeDrawer` function accepts no parameters and closes the drawer, unmounting its contents.
 * For example:
 * ```
 * openDrawer(() => <button onClick={closeDrawer}>Close!</button>)
 * ```
 *
 * `isDrawerOpen` is scoped to this call-site: it is `true` only when the drawer
 * currently open was opened via the `openDrawer` returned by *this* `useDrawer`
 * call (including calls made through a shared wrapper hook). Use
 * `isAnyDrawerOpen` if you need to know whether *any* drawer is open.
 */
export function useDrawer() {
  const context = useContext(DrawerContext);
  const callerId = useId();
  const openDrawerRef = useRef(context.openDrawer);
  useEffect(() => {
    openDrawerRef.current = context.openDrawer;
  });
  const openDrawer = useCallback(
    (renderer: DrawerConfig['renderer'], options: DrawerConfig['options']) => {
      openDrawerRef.current(renderer, options, callerId);
    },
    [callerId]
  );
  return {
    openDrawer,
    closeDrawer: context.closeDrawer,
    panelRef: context.panelRef,
    isDrawerOpen: context.activeDrawerId === callerId,
    isAnyDrawerOpen: context.activeDrawerId !== null,
  };
}

/**
 * Lets the app layout place global drawers around its own chrome. Drawers start
 * `topOffset` pixels from the viewport top (below page banners) and, while
 * `minWidth` is positive, are at least that many pixels wide (to cover a pane
 * docked against the viewport's right edge, such as Seer).
 */
export function useDrawerPlacement({minWidth, topOffset}: DrawerPlacement): void {
  const {setPlacement} = useContext(DrawerContext);
  useLayoutEffect(() => {
    setPlacement({minWidth, topOffset});
    return () => {
      setPlacement(null);
    };
  }, [setPlacement, minWidth, topOffset]);
}
