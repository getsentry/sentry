import type * as React from 'react';
import {useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState} from 'react';
import {css, useTheme} from '@emotion/react';
import {
  ariaHideOutside,
  Overlay,
  UNSAFE_PortalProvider,
  useOverlay,
  usePreventScroll,
} from '@react-aria/overlays';
import {mergeRefs} from '@react-aria/utils';
import {useOverlayTriggerState} from '@react-stately/overlays';
import {AnimatePresence, motion, useIsPresent} from 'motion/react';
import {useStore} from 'zustand';
import {useShallow} from 'zustand/react/shallow';

import {Backdrop} from '@sentry/scraps/backdrop';
import {
  Container,
  ContainerQueryProvider,
  Flex,
  Surface,
  type FlexProps,
} from '@sentry/scraps/layout';
import {useOverlayContext} from '@sentry/scraps/overlayContext';
import {Heading} from '@sentry/scraps/text';
import {TooltipContext} from '@sentry/scraps/tooltip';
import {useTranslation} from '@sentry/scraps/translation/useTranslation';

import {useRegisterOverlayHost} from '../overlayHosts';
import {useOverlayInitialFocus} from '../useOverlayInitialFocus';

import {makeClosableHeader, makeCloseButton, ModalBody, ModalFooter} from './components';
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
    closeEvents === 'all' || closeEvents === 'backdrop-click';

  const containerRef = useRef<HTMLDivElement>(null);
  const [container, setContainer] = useState<HTMLDivElement | null>(null);
  const setContainerRef = useCallback((element: HTMLDivElement | null) => {
    containerRef.current = element;
    setContainer(element);
  }, []);

  // The overlay is fixed, so it is sized to the layout viewport. The on-screen
  // keyboard and pinch zoom only shrink the visual viewport, which would leave
  // the dialog's footer under the keyboard or off screen. Track the visible area.
  useLayoutEffect(() => {
    const viewport = window.visualViewport;
    if (!viewport || !container) {
      return;
    }
    const fitToVisualViewport = () => {
      container.style.setProperty('top', `${viewport.offsetTop}px`);
      container.style.setProperty('height', `${viewport.height}px`);
      container.style.setProperty('bottom', 'auto');
    };
    fitToVisualViewport();
    viewport.addEventListener('resize', fitToVisualViewport);
    viewport.addEventListener('scroll', fitToVisualViewport);
    return () => {
      viewport.removeEventListener('resize', fitToVisualViewport);
      viewport.removeEventListener('scroll', fitToVisualViewport);
      for (const property of ['top', 'height', 'bottom']) {
        container.style.removeProperty(property);
      }
    };
  }, [container]);

  const clickClose = (e: React.MouseEvent) =>
    containerRef.current === e.target &&
    allowBackdropClickClose &&
    closeModal('backdrop-click');

  const onCloseButtonClick = useCallback(() => closeModal('close-button'), [closeModal]);

  const CloseButton = useMemo(
    () => makeCloseButton(onCloseButtonClick),
    [onCloseButtonClick]
  );
  const Header = useMemo(
    () => makeClosableHeader(onCloseButtonClick),
    [onCloseButtonClick]
  );

  const renderProps: ModalRenderProps = {
    CloseButton,
    Header,
    Body: ModalBody,
    Footer: ModalFooter,
    modalContainerRef: containerRef,
    closeModal,
  };

  return (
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
              onEscape={() => closeModal('escape-key')}
              dismissOnEscape={closeEvents === 'all' || closeEvents === 'escape-key'}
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
              css={css`
                z-index: ${theme.zIndex.modal};
                overscroll-behavior: contain;
              `}
              onClick={backdrop ? clickClose : undefined}
            >
              {/* Keep nested React Aria overlays, such as BottomSheet, inside the
                  modal's focus scope. */}
              <UNSAFE_PortalProvider getContainer={() => containerRef.current ?? portal}>
                {/* Render tooltips inside the modal so users can click links and
                    select text in them. */}
                <TooltipContext value={{container}}>
                  <MotionContainer
                    role="dialog"
                    aria-modal
                    tabIndex={-1}
                    width="640px"
                    maxWidth="100%"
                    pointerEvents="auto"
                    padding={{zero: 'xl lg', '3xl': '3xl xl'}}
                    css={[
                      css`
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
                  </MotionContainer>
                </TooltipContext>
              </UNSAFE_PortalProvider>
            </ModalUnderlay>
          </ModalOverlay>
        )}
      </AnimatePresence>
    </ContainerQueryProvider>
  );
}

function ModalOverlay({
  children,
  portal,
}: React.PropsWithChildren<{portal: HTMLDivElement}>) {
  const isPresent = useIsPresent();

  return (
    <Overlay portalContainer={portal} isExiting={!isPresent} shouldContainFocus>
      {children}
    </Overlay>
  );
}

function ModalUnderlay({
  dismissOnEscape,
  onEscape,
  ref,
  restoreFocus,
  ...props
}: FlexProps & {
  dismissOnEscape: boolean;
  onEscape: () => void;
  restoreFocus: () => void;
}) {
  const isPresent = useIsPresent();
  const underlayRef = useRef<HTMLDivElement>(null);
  const mergedRef = useMemo(() => mergeRefs(underlayRef, ref), [ref]);
  const state = useOverlayTriggerState({
    isOpen: isPresent,
    onOpenChange: open => {
      if (!open) {
        onEscape();
      }
    },
  });
  // useModalOverlay would make everything outside the modal inert, including
  // nodes added later. Browser extensions such as password managers inject
  // their prompts into the body, and inert makes them unclickable. Hide the
  // page from assistive tech with aria-hidden instead. FocusScope in Overlay
  // still keeps focus inside the modal.
  const {overlayProps: modalProps} = useOverlay(
    {
      isOpen: state.isOpen,
      onClose: state.close,
      isKeyboardDismissDisabled: !isPresent || !dismissOnEscape,
    },
    underlayRef
  );
  usePreventScroll({isDisabled: !state.isOpen});

  useEffect(() => {
    const underlay = underlayRef.current;
    if (!state.isOpen || !underlay) {
      return;
    }
    return ariaHideOutside([underlay]);
  }, [state.isOpen]);

  useOverlayInitialFocus(underlayRef, {target: 'first-tabbable-or-focusable'});

  useEffect(() => {
    if (!isPresent) {
      restoreFocus();
    }
  }, [isPresent, restoreFocus]);

  return (
    <Flex
      {...props}
      {...modalProps}
      ref={mergedRef}
      tabIndex={-1}
      inert={!isPresent}
      onKeyDown={event => {
        if (!event.defaultPrevented) {
          modalProps.onKeyDown?.(event);
        }
      }}
    />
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
export {makeClosableHeader, makeCloseButton, ModalBody, ModalFooter} from './components';
