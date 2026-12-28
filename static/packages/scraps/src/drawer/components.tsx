import type * as React from 'react';
import {
  createContext,
  Fragment,
  useCallback,
  useContext,
  useMemo,
  useRef,
  useState,
} from 'react';
import {css} from '@emotion/react';
import styled from '@emotion/styled';
import {Overlay} from '@react-aria/overlays';
import {mergeRefs} from '@react-aria/utils';
import {IconClose} from '@sentry/icons/close';
import {useIsPresent} from 'motion/react';

import {Button} from '@sentry/scraps/button';
import {ContainerQueryProvider} from '@sentry/scraps/layout';
import {useOverlayContext} from '@sentry/scraps/overlayContext';
import {SlideOverPanel} from '@sentry/scraps/slideOverPanel';
import {TooltipContext} from '@sentry/scraps/tooltip';
import {useTranslation} from '@sentry/scraps/translation/useTranslation';

import {useModalOverlay} from '../useModalOverlay';
import {useOverlayInitialFocus} from '../useOverlayInitialFocus';

import type {DrawerOptions} from './globalDrawer';
import {
  DEFAULT_WIDTH_PERCENT,
  MAX_WIDTH_PERCENT,
  MIN_WIDTH_PERCENT,
  useDrawerResizing,
} from './useDrawerResizing';

const DrawerWidthContext = createContext<number | undefined>(undefined);

type DrawerContentContextType = Pick<DrawerOptions, 'ariaLabel' | 'onClose'>;

const DrawerContentContext = createContext<DrawerContentContextType>({
  onClose: () => {},
  ariaLabel: 'slide out drawer',
});

export function useDrawerContentContext() {
  return useContext(DrawerContentContext);
}

/**
 * Rendering props for the inner DrawerPanel component. Inherits the shared
 * panel-configuration props directly from DrawerOptions so the two interfaces
 * can't drift. GlobalDrawer-only options (shouldCloseOnLocationChange, onOpen)
 * are consumed before reaching this component.
 */
export interface DrawerPanelProps extends Pick<
  DrawerOptions,
  | 'ariaLabel'
  | 'drawerKey'
  | 'drawerWidth'
  | 'drawerMaxWidth'
  | 'resizable'
  | 'onClose'
  | 'shouldCloseOnInteractOutside'
> {
  children: React.ReactNode;
  /** Required — GlobalDrawer applies the default before passing it down. */
  mode: NonNullable<DrawerOptions['mode']>;
  /** Minimum panel width in pixels, e.g. to cover a pane docked on the right. */
  minPanelWidth?: number;
  ref?: React.Ref<HTMLDivElement>;
  /** Distance in pixels from the viewport top, e.g. to clear page banners. */
  topOffset?: number;
}

export function DrawerPanel(props: DrawerPanelProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const [container, setContainer] = useState<HTMLDivElement | null>(null);
  const setContainerRef = useCallback((element: HTMLDivElement | null) => {
    containerRef.current = element;
    setContainer(element);
  }, []);
  const isBlocking = props.mode === 'blocking';
  const isPresent = useIsPresent();

  // Keep the drawer in its fixed-position container when Overlay creates its portal.
  return (
    <DrawerContainer
      ref={setContainerRef}
      data-test-id={isBlocking ? 'drawer-backdrop' : undefined}
      isBlocking={isBlocking}
    >
      {container && (
        <Overlay
          portalContainer={container}
          disableFocusManagement={!isBlocking}
          isExiting={!isPresent}
        >
          {isBlocking ? (
            <BlockingDrawerPanelContent {...props} containerRef={containerRef} />
          ) : (
            <DrawerPanelContent {...props} />
          )}
        </Overlay>
      )}
    </DrawerContainer>
  );
}

function BlockingDrawerPanelContent({
  containerRef,
  ref,
  shouldCloseOnInteractOutside,
  ...props
}: DrawerPanelProps & {containerRef: React.RefObject<HTMLDivElement | null>}) {
  const panelRef = useRef<HTMLDivElement>(null);
  const {modalProps} = useModalOverlay({
    panelRef,
    underlayRef: containerRef,
    onEscape: props.onClose,
    onBackdropClick(element) {
      if (shouldCloseOnInteractOutside?.(element) === false) {
        // A backdrop press can move focus to the body before Escape reaches the drawer.
        if (element.ownerDocument.activeElement === element.ownerDocument.body) {
          panelRef.current?.focus({preventScroll: true});
        }
        return;
      }
      props.onClose?.();
    },
  });

  return (
    <DrawerPanelContent
      {...props}
      ref={mergeRefs(panelRef, ref)}
      onKeyDown={modalProps.onKeyDown}
    />
  );
}

function DrawerPanelContent({
  ref,
  mode,
  ariaLabel,
  children,
  onClose,
  onKeyDown,
  drawerWidth,
  drawerMaxWidth,
  drawerKey,
  minPanelWidth,
  topOffset,
  resizable = true,
}: DrawerPanelProps & {onKeyDown?: React.KeyboardEventHandler<HTMLDivElement>}) {
  const {panelRef, resizeHandleRef, handleResizeStart, persistedWidthPercent, enabled} =
    useDrawerResizing({drawerKey, drawerWidth, drawerMaxWidth, enabled: resizable});
  const [tooltipContainer, setTooltipContainer] = useState<HTMLDivElement | null>(null);
  const isBlocking = mode === 'blocking';
  const isPresent = useIsPresent();

  // Calculate actual drawer width in pixels
  const actualDrawerWidth =
    (window.innerWidth * (enabled ? persistedWidthPercent : 100)) / 100;

  return (
    <DrawerWidthContext.Provider value={actualDrawerWidth}>
      <DrawerSlidePanel
        mode={mode}
        onKeyDown={onKeyDown}
        tabIndex={isBlocking ? -1 : undefined}
        minPanelWidth={minPanelWidth}
        topOffset={topOffset === undefined ? undefined : `${topOffset}px`}
        height={topOffset === undefined ? undefined : `calc(100% - ${topOffset}px)`}
        ariaLabel={ariaLabel}
        position="right"
        ref={mergeRefs(panelRef, ref, (node: HTMLDivElement | null) =>
          setTooltipContainer(node)
        )}
        panelWidth="var(--drawer-width)" // Initial width only
        className="drawer-panel"
      >
        {drawerKey && enabled && (
          <ResizeHandle
            ref={resizeHandleRef}
            onMouseDown={handleResizeStart}
            data-at-min-width={(persistedWidthPercent <= MIN_WIDTH_PERCENT).toString()}
            data-at-max-width={(
              Math.abs(persistedWidthPercent - MAX_WIDTH_PERCENT) < 1
            ).toString()}
          />
        )}
        <TooltipContext value={{container: tooltipContainer}}>
          <DrawerContentContext value={{onClose, ariaLabel}}>
            {children}
            {/* Keep this last so the content's focus effects, including autoFocus,
                run before the drawer applies its default focus. */}
            {isBlocking && isPresent && <DrawerInitialFocus panelRef={panelRef} />}
          </DrawerContentContext>
        </TooltipContext>
      </DrawerSlidePanel>
    </DrawerWidthContext.Provider>
  );
}

function DrawerInitialFocus({panelRef}: {panelRef: React.RefObject<HTMLDivElement>}) {
  useOverlayInitialFocus(panelRef, {target: 'first-tabbable', scrollIntoView: true});
  return null;
}

export interface DrawerHeaderProps {
  children?: React.ReactNode;
  className?: string;
  /**
   * If true, hides the spacer bar separating close button from custom header content
   */
  hideBar?: boolean;
  /**
   * If true, hides the close button
   */
  hideCloseButton?: boolean;
  /**
   * If true, hides the label of the close button
   */
  hideCloseButtonText?: boolean;
  ref?: React.Ref<HTMLHeadingElement>;
}

export function DrawerHeader({
  ref,
  className,
  children = null,
  hideBar = false,
  hideCloseButton = false,
  hideCloseButtonText = false,
}: DrawerHeaderProps) {
  const {onClose} = useDrawerContentContext();
  const {headerHeight} = useOverlayContext();
  const {t} = useTranslation();

  return (
    <Header
      ref={ref}
      className={className}
      hideCloseButton={hideCloseButton}
      hideBar={hideBar}
      height={headerHeight}
    >
      {!hideCloseButton && (
        <Fragment>
          <Button
            variant="transparent"
            size="xs"
            aria-label={t('Close Drawer')}
            icon={<IconClose />}
            onClick={onClose}
          >
            {!hideCloseButtonText && t('Close')}
          </Button>
          {!hideBar && <HeaderBar />}
        </Fragment>
      )}
      {children}
    </Header>
  );
}

const HeaderBar = styled('div')`
  margin: 0 ${p => p.theme.space.xl};
  margin-left: ${p => p.theme.space.md};
  align-self: stretch;
  border-right: 1px solid ${p => p.theme.tokens.border.primary};
`;

const Header = styled('header')<{
  height?: string;
  hideBar?: boolean;
  hideCloseButton?: boolean;
}>`
  position: sticky;
  top: 0;
  z-index: ${p => p.theme.zIndex.drawer + 1};
  background: ${p => p.theme.tokens.background.primary};
  justify-content: flex-start;
  display: flex;
  flex-shrink: 0;
  gap: ${p => (p.hideBar ? p.theme.space.md : 0)};
  padding: ${p => p.theme.space.lg};
  /* oxlint-disable-next-line @sentry/scraps/use-semantic-token */
  box-shadow: ${p => p.theme.tokens.border.primary} 0 1px;
  padding-left: ${p => p.theme.space.lg};
  padding-top: ${p => (p.hideCloseButton ? p.theme.space.lg : p.theme.space.sm)};
  padding-bottom: ${p => (p.hideCloseButton ? p.theme.space.lg : p.theme.space.sm)};
  ${p =>
    p.height &&
    css`
      --drawer-header-height: ${p.height};
      height: var(--drawer-header-height);
      box-sizing: border-box;
      align-items: center;
      box-shadow: none;
      border-bottom: 1px solid ${p.theme.tokens.border.primary};
    `}
`;

export function DrawerBody({ref, ...props}: React.ComponentProps<'aside'>) {
  const bodyRef = useRef<HTMLElement>(null);
  const refs = useMemo(() => mergeRefs(ref, bodyRef), [ref]);

  return (
    <ContainerQueryProvider elementRef={bodyRef}>
      <DrawerBodyElement ref={refs} {...props} />
    </ContainerQueryProvider>
  );
}

const DrawerBodyElement = styled('aside')`
  container-type: inline-size;
  padding: ${p => p.theme.space.xl} 24px;
  font-size: ${p => p.theme.font.size.md};
`;

const DrawerContainer = styled('div')<{isBlocking: boolean}>`
  position: fixed;
  inset: 0;
  z-index: ${p => p.theme.zIndex.drawer};
  /* A blocking drawer takes backdrop clicks here, because the real backdrop is inert. */
  pointer-events: ${p => (p.isBlocking ? 'auto' : 'none')};

  @media (max-width: ${p => p.theme.breakpoints.sm}) {
    overflow-x: auto;
    pointer-events: auto;
  }
`;

const DrawerSlidePanel = styled(SlideOverPanel)<{minPanelWidth?: number}>`
  border-left: 1px solid ${p => p.theme.tokens.border.primary};
  position: relative;
  pointer-events: auto;
  height: ${p => p.height ?? '100%'};

  /* Extend the panel's background 20px past its right edge so the bounce-in
     overshoot doesn't briefly expose the page beneath. A box-shadow is used
     (vs. a pseudo-element) because the panel's own overflow: auto would clip
     anything positioned outside its bounds. */
  /* oxlint-disable-next-line @sentry/scraps/use-semantic-token -- Extend the drawer background beyond its scrollable bounds. */
  box-shadow:
    20px 0 0 ${p => p.theme.tokens.background.overlay},
    ${p => p.theme.shadow.high};

  --drawer-width: ${DEFAULT_WIDTH_PERCENT}%;
  --drawer-min-width: ${MIN_WIDTH_PERCENT}%;
  --drawer-max-width: ${MAX_WIDTH_PERCENT}%;

  width: clamp(
    var(--drawer-min-width),
    var(--drawer-width),
    var(--drawer-max-width)
  ) !important;

  /* A drawer narrower than a pane docked against the viewport's right edge
     (Seer) would leave a strip of that pane showing beside it. */
  ${p =>
    p.minPanelWidth
      ? css`
          min-width: ${p.minPanelWidth}px;
        `
      : null}

  @media (max-width: ${p => p.theme.breakpoints.sm}) {
    top: ${p => p.topOffset ?? 0};
    bottom: 0;
    left: 0;
    right: 0;
    border: none;
    box-shadow: none;
    /* Full screen here, so clear the iOS notch and home indicator on every side. */
    padding: 0 var(--safe-area-right, 0px) var(--safe-area-bottom, 0px)
      var(--safe-area-left, 0px);
    /* Without this, the base SlideOverPanel's overscroll-behavior: contain blocks horizontal scroll chaining. */
    overscroll-behavior-x: auto;
  }

  &[data-resizing] {
    /* Hide scrollbars during resize */
    overflow: hidden !important;

    /* Hide scrollbars in Firefox */
    scrollbar-width: none;

    /* Hide scrollbars in WebKit browsers */
    &::-webkit-scrollbar {
      display: none;
    }

    /* Apply to all scrollable children */
    * {
      scrollbar-width: none;

      &::-webkit-scrollbar {
        display: none;
      }
    }
  }
`;

const ResizeHandle = styled('div')`
  position: absolute;
  left: -2px;
  top: 0;
  bottom: 0;
  width: 8px;
  cursor: ew-resize;
  z-index: ${p => p.theme.zIndex.drawer + 2};

  &[data-at-min-width='true'] {
    cursor: w-resize;
  }

  &[data-at-max-width='true'] {
    cursor: e-resize;
  }

  &:hover,
  &:active {
    &::after {
      background: ${p => p.theme.tokens.graphics.accent.vibrant};
    }
  }

  &::after {
    content: '';
    position: absolute;
    left: 2px;
    top: 0;
    bottom: 0;
    width: 4px;
    opacity: 0.8;
    background: transparent;
    transition: background 0.1s ease;
  }

  &[data-resizing]::after {
    background: ${p => p.theme.tokens.graphics.accent.vibrant};
  }
`;

export const DrawerComponents = {DrawerBody, DrawerHeader, DrawerPanel};
