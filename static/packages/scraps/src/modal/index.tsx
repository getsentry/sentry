import type * as React from 'react';
import {useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState} from 'react';
import {createPortal} from 'react-dom';
import {css, useTheme} from '@emotion/react';
import {FocusScope} from '@react-aria/focus';
import {ariaHideOutside, UNSAFE_PortalProvider} from '@react-aria/overlays';
import {AnimatePresence, motion, useIsPresent} from 'framer-motion';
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
import {useScrollLock} from '@sentry/scraps/useScrollLock';

import {useRegisterOverlayHost} from '../overlayHosts';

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
  const getAppElement = modal?.getAppElement;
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
  useEffect(() => {
    const root = getAppElement?.();
    const previousAriaHidden = root?.getAttribute('aria-hidden');
    let restoreBackground = () => {};

    const reset = () => {
      scrollLock.release();
      restoreBackground();
      document.removeEventListener('keydown', handleEscapeClose);
      const target = getReturnFocus?.();
      (target?.isConnected ? target : triggerElement)?.focus();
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

      document.addEventListener('keydown', handleEscapeClose);
    } else {
      reset();
    }

    return reset;
  }, [
    portal,
    handleEscapeClose,
    visible,
    scrollLock,
    triggerElement,
    getAppElement,
    getReturnFocus,
  ]);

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
  const [pausedModalId, setPausedModalId] = useState<number>();
  const setFocusContainmentPaused = (paused: boolean) => {
    setPausedModalId(paused ? modalId : undefined);
  };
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
    setFocusContainmentPaused,
    closeModal,
  };

  return createPortal(
    <ContainerQueryProvider elementRef={portalRef}>
      <AnimatePresence>
        {backdrop && visible && (
          <Backdrop
            key="backdrop"
            zIndex="modal"
            {...(typeof backdrop === 'object' ? backdrop : {})}
          />
        )}
      </AnimatePresence>
      <AnimatePresence>
        {visible && (
          <ModalFrame
            paused={pausedModalId === modalId}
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
            `}
            onClick={backdrop ? clickClose : undefined}
          >
            <UNSAFE_PortalProvider getContainer={() => containerRef.current ?? portal}>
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
          </ModalFrame>
        )}
      </AnimatePresence>
    </ContainerQueryProvider>,
    portal
  );
}

function ModalFrame({paused, ...props}: FlexProps & {paused: boolean}) {
  const isPresent = useIsPresent();
  return (
    <FocusScope autoFocus contain={isPresent && !paused}>
      <Flex {...props} inert={!isPresent} />
    </FocusScope>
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
