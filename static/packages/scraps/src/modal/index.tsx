import type * as React from 'react';
import {useCallback, useEffect, useLayoutEffect, useRef, useState} from 'react';
import {createPortal} from 'react-dom';
import {css, keyframes, useTheme} from '@emotion/react';
import {ariaHideOutside, UNSAFE_PortalProvider} from '@react-aria/overlays';
import type {FocusTrap} from 'focus-trap';
import {useStore} from 'zustand';
import {useShallow} from 'zustand/react/shallow';

import {Backdrop} from '@sentry/scraps/backdrop';
import {Container, ContainerQueryProvider, Flex, Surface} from '@sentry/scraps/layout';
import {useOverlayContext} from '@sentry/scraps/overlayContext';
import {Presence, useExitAnimation} from '@sentry/scraps/presence';
import {Heading} from '@sentry/scraps/text';
import {TooltipContext} from '@sentry/scraps/tooltip';
import {useTranslation} from '@sentry/scraps/translation/useTranslation';
import {useScrollLock} from '@sentry/scraps/useScrollLock';

import {useRegisterOverlayHost} from '../overlayHosts';

import {makeClosableHeader, makeCloseButton, ModalBody, ModalFooter} from './components';
import {DefaultModalBoundary} from './errorBoundary';
import {getFocusTrap, loadFocusTrap, type FocusTrapModule} from './focusTrapRuntime';
import {getModalPortal} from './portal';
import {
  closeModal as closeModalAction,
  modalStore,
  openModal,
  selectIsModalOpen,
  setFocusTrap,
} from './state';
import type {ModalOptions, ModalRenderer, ModalRenderProps} from './types';

const dialogEnter = keyframes`
  from {
    opacity: 0;
    transform: scale(0.98);
  }
`;

const dialogExit = keyframes`
  to {
    opacity: 0;
    transform: scale(0.99);
  }
`;

/**
 * The dialog box. Scales in on mount and, inside a `<Presence>`, out before it
 * unmounts.
 */
function ModalDialog({
  children,
  modalCss,
}: {
  children: React.ReactNode;
  modalCss: ModalOptions['modalCss'];
}) {
  const theme = useTheme();
  const ref = useRef<HTMLDivElement>(null);
  const isPresent = useExitAnimation(ref);

  return (
    <Container
      ref={ref}
      role="dialog"
      aria-modal
      width="640px"
      maxWidth="100%"
      pointerEvents="auto"
      padding={{zero: 'xl lg', '3xl': '3xl xl'}}
      data-exiting={isPresent ? undefined : ''}
      css={[
        css`
          margin-top: 64px;
          @container (min-width: ${theme.container['3xl']}) {
            margin-top: 50px;
          }

          animation: ${dialogEnter} ${theme.motion.enter.moderate};

          &[data-exiting] {
            animation: ${dialogExit} ${theme.motion.exit.fast} forwards;
          }

          @media (prefers-reduced-motion: reduce) {
            &,
            &[data-exiting] {
              animation: none;
            }
          }
        `,
        modalCss,
      ]}
    >
      {children}
    </Container>
  );
}

function useModalStore() {
  const store = useStore(
    modalStore,
    useShallow(state => ({
      modalId: state.modalId,
      renderer: state.renderer,
      options: state.options,
      triggerElement: state.triggerElement,
    }))
  );
  return {...store, visible: selectIsModalOpen(store)};
}

// Call the renderer below the boundary so errors in the callback are caught too.
function ModalContent({
  renderer,
  renderProps,
}: {
  renderProps: ModalRenderProps;
  renderer: ModalRenderer | null;
}) {
  return renderer?.(renderProps);
}

export function GlobalModal() {
  useRegisterOverlayHost('GlobalModal');
  const [portal] = useState(getModalPortal);
  useLayoutEffect(() => {
    if (!portal.isConnected) {
      document.body.appendChild(portal);
    }
  }, [portal]);
  return <ModalHost portal={portal} />;
}

function ModalHost({portal}: {portal: HTMLDivElement}) {
  const {modalId, renderer, options, visible, triggerElement} = useModalStore();
  const {location, modal} = useOverlayContext();
  const getAppElement = modal?.getAppElement;
  const Boundary = modal?.boundaryComponent ?? DefaultModalBoundary;
  const theme = useTheme();
  const {t} = useTranslation();
  const closeEvents = options.closeEvents ?? 'all';

  const closeModal = useCallback(
    (reason?: 'close-button' | 'backdrop-click' | 'escape-key') => {
      options.onClose?.(reason);

      closeModalAction();
    },
    [options]
  );

  const handleEscapeClose = useCallback(
    (e: KeyboardEvent) => {
      if (
        e.key !== 'Escape' ||
        e.defaultPrevented ||
        closeEvents === 'none' ||
        closeEvents === 'backdrop-click'
      ) {
        return;
      }

      closeModal('escape-key');
    },
    [closeModal, closeEvents]
  );

  const scrollLock = useScrollLock(document.body);
  // Portals retain the app's React context but leave its DOM query containers.
  // Use the portal's breakpoint here so responsive props agree with its CSS
  // container queries instead of inheriting the app's breakpoint.
  const portalRef = useRef(portal);
  const getPortalContainer = useCallback(() => portal, [portal]);
  const focusTrap = useRef<FocusTrap | null>(null);

  const installTrap = useCallback(
    (module: FocusTrapModule) => {
      if (focusTrap.current) {
        return focusTrap.current;
      }
      const trap = module.createFocusTrap(portal, {
        preventScroll: true,
        escapeDeactivates: false,
        fallbackFocus: portal,
        allowOutsideClick: true,
      });
      focusTrap.current = trap;
      setFocusTrap(trap);
      return trap;
    },
    [portal]
  );

  useEffect(() => {
    const module = getFocusTrap();
    if (module) {
      installTrap(module);
    }
    return () => {
      const trap = focusTrap.current;
      if (!trap) {
        return;
      }
      trap.deactivate({returnFocus: false});
      focusTrap.current = null;
      if (modalStore.getState().focusTrap === trap) {
        setFocusTrap(undefined);
      }
    };
  }, [installTrap]);

  // The first modal to open fetches focus-trap. The trap is installed without
  // a state update: re-rendering the host would remount the modal's header.
  useEffect(() => {
    if (!visible || focusTrap.current) {
      return;
    }
    let cancelled = false;
    loadFocusTrap().then(
      module => {
        if (cancelled) {
          return;
        }
        const trap = installTrap(module);
        // The modal can have closed while focus-trap was loading.
        if (selectIsModalOpen(modalStore.getState())) {
          trap.activate();
        }
      },
      () => {}
    );
    return () => {
      cancelled = true;
    };
  }, [visible, installTrap]);

  useEffect(() => {
    const root = getAppElement?.();
    const previousAriaHidden = root?.getAttribute('aria-hidden');
    let restoreBackground = () => {};

    const reset = () => {
      scrollLock.release();
      restoreBackground();
      focusTrap.current?.deactivate({returnFocus: false});
      document.removeEventListener('keydown', handleEscapeClose);
      triggerElement?.focus();
    };

    if (visible) {
      scrollLock.acquire();
      if (root) {
        root.setAttribute('aria-hidden', 'true');
        restoreBackground = () => {
          if (previousAriaHidden === null || previousAriaHidden === undefined) {
            root.removeAttribute('aria-hidden');
          } else {
            root.setAttribute('aria-hidden', previousAriaHidden);
          }
        };
      } else if (!getAppElement) {
        restoreBackground = ariaHideOutside([portal]);
      }
      focusTrap.current?.activate();

      document.addEventListener('keydown', handleEscapeClose);
    } else {
      reset();
    }

    return reset;
  }, [portal, handleEscapeClose, visible, scrollLock, triggerElement, getAppElement]);

  const pathname = location?.pathname;
  // A modal can open before this host mounts. Keep it open on mount and close
  // it only when the pathname changes later.
  const previousPathname = useRef(pathname);
  useEffect(() => {
    if (previousPathname.current !== pathname) {
      closeModalAction();
    }
    previousPathname.current = pathname;
  }, [pathname]);

  const backdrop = options.backdrop ?? true;

  const allowBackdropClickClose =
    closeEvents === 'all' || closeEvents === 'backdrop-click';

  const containerRef = useRef<HTMLDivElement>(null);
  const clickClose = (e: React.MouseEvent) =>
    containerRef.current === e.target &&
    allowBackdropClickClose &&
    closeModal('backdrop-click');

  const onCloseButtonClick = useCallback(() => closeModal('close-button'), [closeModal]);

  const renderProps: ModalRenderProps = {
    CloseButton: makeCloseButton(onCloseButtonClick),
    Header: makeClosableHeader(onCloseButtonClick),
    Body: ModalBody,
    Footer: ModalFooter,
    modalContainerRef: containerRef,
    closeModal,
  };
  const {Header} = renderProps;

  return createPortal(
    // React Aria overlays, like BottomSheet, must render inside the focus trap.
    <UNSAFE_PortalProvider getContainer={getPortalContainer}>
      <ContainerQueryProvider elementRef={portalRef}>
        <Presence>
          {backdrop && visible && (
            <Backdrop
              zIndex="modal"
              {...(typeof backdrop === 'object' ? backdrop : {})}
            />
          )}
        </Presence>
        <Flex
          data-test-id="modal-backdrop"
          ref={containerRef}
          position="fixed"
          top="0"
          bottom="0"
          left="0"
          right="var(--scrollbar-size, 0)"
          justify="center"
          align="start"
          overflowY="auto"
          css={css`
            z-index: ${theme.zIndex.modal};
          `}
          style={{pointerEvents: visible ? 'auto' : 'none'}}
          onClick={backdrop ? clickClose : undefined}
        >
          <TooltipContext
            value={{
              // To ensure tooltips within the modal remain interactive (e.g., clickable or selectable),
              // they need to be rendered inside the modal's DOM node.
              container: portal,
            }}
          >
            <Presence>
              {visible && (
                <ModalDialog modalCss={options.modalCss}>
                  <Surface variant="overlay" elevation="high">
                    {p => (
                      <Container
                        role="document"
                        position="relative"
                        padding={{zero: '3xl 2xl', '3xl': '3xl'}}
                        {...p}
                      >
                        <Boundary
                          resetKey={modalId}
                          onDismiss={onCloseButtonClick}
                          header={
                            <Header>
                              <Heading as="h2">{t('Something went wrong')}</Heading>
                            </Header>
                          }
                        >
                          <ModalContent renderer={renderer} renderProps={renderProps} />
                        </Boundary>
                      </Container>
                    )}
                  </Surface>
                </ModalDialog>
              )}
            </Presence>
          </TooltipContext>
        </Flex>
      </ContainerQueryProvider>
    </UNSAFE_PortalProvider>,
    portal
  );
}

/**
 * Hook to open and close the global modal.
 *
 * ```tsx
 * const {openModal, closeModal, isOpen} = useModal();
 *
 * openModal(({Header, Body, Footer, closeModal}) => (
 *   <Fragment>
 *     <Header closeButton>Title</Header>
 *     <Body>Content</Body>
 *     <Footer>
 *       <Button onClick={closeModal}>Done</Button>
 *     </Footer>
 *   </Fragment>
 * ));
 * ```
 */
interface UseModalReturn {
  closeModal: () => void;
  isOpen: boolean;
  openModal: (renderer: ModalRenderer, options?: ModalOptions) => void;
  /** @deprecated Use `isOpen` instead. */
  visible: boolean;
  focusTrap?: FocusTrap;
}

export function useModal(): UseModalReturn {
  const isOpen = useStore(modalStore, selectIsModalOpen);
  const focusTrap = useStore(modalStore, state => state.focusTrap);
  return {openModal, closeModal: closeModalAction, isOpen, visible: isOpen, focusTrap};
}

export {openModal, closeModal, isModalOpen, subscribeToModalOpen} from './state';
export type {
  ModalOptions,
  ModalRenderProps,
  ModalRenderer,
  ModalBoundaryProps,
} from './types';

/** @internal only used in tests & stories */
export {makeClosableHeader, makeCloseButton, ModalBody, ModalFooter} from './components';
