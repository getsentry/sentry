import type * as React from 'react';
import {
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import {css, useTheme} from '@emotion/react';
import {Overlay, UNSAFE_PortalProvider} from '@react-aria/overlays';
import {mergeRefs} from '@react-aria/utils';
import {HotkeysProvider} from '@tanstack/react-hotkeys';
import {AnimatePresence, motion, useIsPresent} from 'motion/react';
import {useStore} from 'zustand';
import {useShallow} from 'zustand/react/shallow';

import {Backdrop} from '@sentry/scraps/backdrop';
import {
  ALWAYS_AVAILABLE_HOTKEY_SCOPE,
  MODAL_HOTKEY_SCOPE,
} from '@sentry/scraps/hotkey/scopes';
import {
  Container,
  ContainerQueryProvider,
  Flex,
  Surface,
  type FlexProps,
} from '@sentry/scraps/layout';
import {useOverlayContext} from '@sentry/scraps/overlayContext';
import {TooltipContext} from '@sentry/scraps/tooltip';
import {useTranslation} from '@sentry/scraps/translation/useTranslation';

import {useRegisterOverlayHost} from '../overlayHosts';
import {useModalOverlay} from '../useModalOverlay';
import {useOverlayInitialFocus} from '../useOverlayInitialFocus';

import {makeClosableHeader, ModalBody, ModalFooter} from './components';
import {DefaultModalBoundary} from './errorBoundary';
import {getModalPortal} from './portal';
import {
  closeModal as closeModalAction,
  modalStore,
  openModal,
  selectIsModalOpen,
} from './state';
import type {ModalOptions, ModalRenderer, ModalRenderProps} from './types';

const MotionContainer = motion.create(Container);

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
  const Boundary = modal?.boundaryComponent ?? DefaultModalBoundary;
  const theme = useTheme();
  const {t} = useTranslation();
  const closeEvents = options.closeEvents ?? 'all';
  const {getReturnFocus} = options;

  const closeModal = useCallback(
    (reason?: 'close-button' | 'backdrop-click' | 'escape-key') => {
      options.onClose?.(reason);

      closeModalAction();
    },
    [options]
  );

  // Portals retain the app's React context but leave its DOM query containers.
  // Use the portal's breakpoint here so responsive props agree with its CSS
  // container queries instead of inheriting the app's breakpoint.
  const portalRef = useRef(portal);
  const restoreFocus = useCallback(() => {
    const target = getReturnFocus?.();
    (target?.isConnected ? target : triggerElement)?.focus();
  }, [getReturnFocus, triggerElement]);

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
    backdrop && (closeEvents === 'all' || closeEvents === 'backdrop-click');
  const allowEscape = closeEvents === 'all' || closeEvents === 'escape-key';

  const panelRef = useRef<HTMLDivElement>(null);
  const containerRef = useRef<HTMLDivElement>(null);
  const [container, setContainer] = useState<HTMLDivElement | null>(null);
  const setContainerRef = useCallback((element: HTMLDivElement | null) => {
    containerRef.current = element;
    setContainer(element);
  }, []);

  const onCloseButtonClick = useCallback(() => closeModal('close-button'), [closeModal]);

  const titleId = useId();
  const descriptionId = useId();
  const Header = useMemo(
    () => makeClosableHeader(onCloseButtonClick, titleId, descriptionId),
    [onCloseButtonClick, titleId, descriptionId]
  );

  const renderProps: ModalRenderProps = {
    Header,
    Body: ModalBody,
    Footer: ModalFooter,
    modalContainerRef: containerRef,
    closeModal,
  };

  return (
    // While open, the modal owns the keyboard: page hotkeys pause, wherever
    // focus is, and hotkeys registered inside the modal run.
    <HotkeysProvider
      scope={MODAL_HOTKEY_SCOPE}
      exclusive={{allow: [ALWAYS_AVAILABLE_HOTKEY_SCOPE]}}
      enabled={visible}
    >
      <ContainerQueryProvider elementRef={portalRef}>
        <AnimatePresence>
          {visible && (
            <ModalOverlay portal={portal}>
              {backdrop && (
                <Backdrop
                  zIndex="modal"
                  {...(typeof backdrop === 'object' ? backdrop : {})}
                />
              )}
              <ModalUnderlay
                restoreFocus={restoreFocus}
                panelRef={panelRef}
                onEscape={allowEscape ? () => closeModal('escape-key') : undefined}
                onBackdropClick={
                  allowBackdropClickClose ? () => closeModal('backdrop-click') : undefined
                }
                data-test-id="modal-backdrop"
                ref={setContainerRef}
                position="fixed"
                top="0"
                bottom="0"
                left="0"
                right="var(--scrollbar-size, 0)"
                justify="center"
                align="start"
                overflowY="auto"
                // oxlint-disable-next-line react/todo
                css={css`
                  z-index: ${theme.zIndex.modal};
                `}
              >
                {/* Keep nested React Aria overlays, such as BottomSheet, inside the
                    modal's focus scope. */}
                <UNSAFE_PortalProvider
                  getContainer={() => containerRef.current ?? portal}
                >
                  {/* Render tooltips inside the modal so users can click links and
                      select text in them. */}
                  <TooltipContext value={{container}}>
                    {/* Let clicks on the transparent padding reach the backdrop. */}
                    <MotionContainer
                      ref={panelRef}
                      role="dialog"
                      aria-modal
                      aria-labelledby={titleId}
                      aria-describedby={descriptionId}
                      tabIndex={-1}
                      width="640px"
                      maxWidth="100%"
                      pointerEvents="none"
                      padding={{zero: 'xl lg', '3xl': '3xl xl'}}
                      css={[
                        // oxlint-disable-next-line react/todo
                        css`
                          outline: none;
                          margin-top: 64px;
                          @container (min-width: ${theme.container['3xl']}) {
                            margin-top: 50px;
                          }
                        `,
                        options.modalCss,
                      ]}
                      initial={{opacity: 0, scale: 0.98}}
                      animate={{opacity: 1, scale: 1}}
                      exit={{
                        opacity: 0,
                        scale: 0.99,
                        transition: theme.motion.framer.exit.fast,
                      }}
                      transition={theme.motion.framer.enter.moderate}
                    >
                      <Surface variant="overlay" elevation="high">
                        {p => (
                          <Container
                            role="document"
                            position="relative"
                            pointerEvents="auto"
                            padding={{zero: '3xl 2xl', '3xl': '3xl'}}
                            {...p}
                          >
                            <Boundary
                              resetKey={modalId}
                              onDismiss={onCloseButtonClick}
                              header={<Header title={t('Something went wrong')} />}
                            >
                              <ModalContent
                                renderer={renderer}
                                renderProps={renderProps}
                              />
                            </Boundary>
                          </Container>
                        )}
                      </Surface>
                    </MotionContainer>
                  </TooltipContext>
                </UNSAFE_PortalProvider>
              </ModalUnderlay>
            </ModalOverlay>
          )}
        </AnimatePresence>
      </ContainerQueryProvider>
    </HotkeysProvider>
  );
}

function ModalOverlay({
  children,
  portal,
}: React.PropsWithChildren<{portal: HTMLDivElement}>) {
  const isPresent = useIsPresent();
  const theme = useTheme();

  // The portal is a query container with no height of its own. Safari before 18.4
  // makes a query container the containing block of its fixed descendants, which
  // sizes the backdrop and dialog to the empty portal. While the overlay is mounted
  // (through its exit animation), give the portal the viewport's box.
  useLayoutEffect(() => {
    const viewportBox = {
      position: 'fixed',
      inset: '0',
      'z-index': `${theme.zIndex.modal}`,
    };
    for (const [property, value] of Object.entries(viewportBox)) {
      portal.style.setProperty(property, value);
    }
    return () => {
      for (const property of Object.keys(viewportBox)) {
        portal.style.removeProperty(property);
      }
    };
  }, [portal, theme.zIndex.modal]);

  return (
    <Overlay portalContainer={portal} isExiting={!isPresent}>
      {children}
    </Overlay>
  );
}

function ModalUnderlay({
  panelRef,
  onBackdropClick,
  onEscape,
  ref,
  restoreFocus,
  ...props
}: FlexProps & {
  panelRef: React.RefObject<HTMLDivElement | null>;
  restoreFocus: () => void;
  onBackdropClick?: () => void;
  onEscape?: () => void;
}) {
  const isPresent = useIsPresent();
  const underlayRef = useRef<HTMLDivElement>(null);
  const mergedRef = useMemo(() => mergeRefs(underlayRef, ref), [ref]);
  const {modalProps} = useModalOverlay({
    panelRef,
    underlayRef,
    onBackdropClick,
    onEscape,
  });

  useOverlayInitialFocus(underlayRef, {target: 'first-tabbable-or-focusable'});

  useEffect(() => {
    if (!isPresent) {
      restoreFocus();
    }
  }, [isPresent, restoreFocus]);

  return (
    <Flex {...props} {...modalProps} ref={mergedRef} tabIndex={-1} inert={!isPresent} />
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
 *     <Header title="Title" />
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
}

export function useModal(): UseModalReturn {
  const isOpen = useStore(modalStore, selectIsModalOpen);
  return {openModal, closeModal: closeModalAction, isOpen, visible: isOpen};
}

export {openModal, closeModal, isModalOpen, subscribeToModalOpen} from './state';
export type {
  ModalOptions,
  ModalRenderProps,
  ModalRenderer,
  ModalBoundaryProps,
} from './types';

/** @internal only used in tests & stories */
export {makeClosableHeader, ModalBody, ModalFooter} from './components';
