import {
  useEffect,
  useRef,
  useState,
  type PointerEvent as ReactPointerEvent,
  type ReactNode,
} from 'react';
import {css, useTheme} from '@emotion/react';
import {DismissButton, Overlay, type ModalOverlayAria} from '@react-aria/overlays';
import {useViewportSize} from '@react-aria/utils';
import {useOverlayTriggerState, type OverlayTriggerState} from '@react-stately/overlays';
import {HotkeysProvider} from '@tanstack/react-hotkeys';
import {AnimatePresence, motion, useDragControls, useIsPresent} from 'motion/react';

import {Backdrop} from '@sentry/scraps/backdrop';
import {
  ALWAYS_AVAILABLE_HOTKEY_SCOPE,
  BOTTOM_SHEET_HOTKEY_SCOPE,
} from '@sentry/scraps/hotkey/scopes';
import {Container, Flex, Stack, type StackProps} from '@sentry/scraps/layout';
import {TooltipContext} from '@sentry/scraps/tooltip';

import {useModalOverlay} from '../useModalOverlay';
import {useOverlayInitialFocus} from '../useOverlayInitialFocus';

export type BottomSheetProps = {
  children: ReactNode;
  isOpen: boolean;
  /** Called when the sheet asks to close, for example on Escape or a drag down. */
  onOpenChange: (isOpen: boolean) => void;
  id?: string;
} & (
  | {'aria-label': string; 'aria-labelledby'?: never}
  | {'aria-labelledby': string; 'aria-label'?: never}
);

/** The sheet's visual surface, without positioning or dialog behavior. */
export function BottomSheetPanel({children, ...props}: StackProps) {
  const theme = useTheme();

  return (
    <Stack
      background="overlay"
      borderColor="primary"
      radius="xl xl 0 0"
      overflow="hidden"
      // oxlint-disable-next-line react/todo
      css={css`
        box-sizing: border-box;
        box-shadow: ${theme.shadow.high};
        padding-bottom: env(safe-area-inset-bottom, 0px);
      `}
      {...props}
    >
      <Flex
        aria-hidden="true"
        data-test-id="bottom-sheet-handle"
        flexShrink={0}
        justify="center"
        padding="md"
      >
        <Container width="32px" height="4px" radius="full" background="tertiary" />
      </Flex>
      <Stack overflow="auto" overscrollBehavior="contain" minHeight="0">
        {children}
      </Stack>
    </Stack>
  );
}

const MotionSheet = motion.create(
  ({modalProps, ...props}: StackProps & Pick<ModalOverlayAria, 'modalProps'>) => (
    <BottomSheetPanel {...props} {...modalProps} />
  )
);

type ActiveGesture = {pointerId: number} & (
  | {kind: 'undecided'; startY: number}
  | {kind: 'scrolling'}
  | {kind: 'pendingDrag'}
  | {kind: 'dragging'}
);
type Gesture = {kind: 'idle'} | ActiveGesture;

function getInitialGesture(
  target: Element,
  {currentTarget, pointerId, clientY}: ReactPointerEvent<HTMLDivElement>
): ActiveGesture {
  let gesture: ActiveGesture = {kind: 'dragging', pointerId};
  for (
    let element: Element | null = target;
    element && element !== currentTarget;
    element = element.parentElement
  ) {
    if (element.matches('input, textarea, select, [contenteditable]')) {
      return {kind: 'scrolling', pointerId};
    }

    if (element.scrollHeight > element.clientHeight) {
      const {overflowY} = getComputedStyle(element);
      if (overflowY === 'auto' || overflowY === 'scroll') {
        if (element.scrollTop > 0) {
          return {kind: 'scrolling', pointerId};
        }
        gesture = {kind: 'undecided', pointerId, startY: clientY};
      }
    }
  }
  return gesture;
}

function resolveDirection(gesture: ActiveGesture, clientY: number): ActiveGesture {
  if (gesture.kind !== 'undecided') {
    return gesture;
  }
  return {
    kind: clientY > gesture.startY ? 'pendingDrag' : 'scrolling',
    pointerId: gesture.pointerId,
  };
}

type SheetContentProps = Omit<BottomSheetProps, 'isOpen' | 'onOpenChange'> & {
  state: OverlayTriggerState;
};

export function BottomSheet({isOpen, onOpenChange, ...props}: BottomSheetProps) {
  const state = useOverlayTriggerState({isOpen, onOpenChange});

  return (
    <AnimatePresence>
      {state.isOpen && <SheetOverlay {...props} state={state} />}
    </AnimatePresence>
  );
}

function SheetOverlay(props: SheetContentProps) {
  const isPresent = useIsPresent();

  return (
    <Overlay isExiting={!isPresent}>
      <Backdrop aria-hidden="true" zIndex="modal" />
      <SheetContent {...props} />
    </Overlay>
  );
}

function SheetContent({children, id, state, ...label}: SheetContentProps) {
  const ref = useRef<HTMLDivElement>(null);
  const underlayRef = useRef<HTMLDivElement>(null);
  const gesture = useRef<Gesture>({kind: 'idle'});
  const [sheet, setSheet] = useState<HTMLDivElement | null>(null);
  const theme = useTheme();
  const {height} = useViewportSize();
  const isPresent = useIsPresent();
  const dragControls = useDragControls();

  const {modalProps, underlayProps} = useModalOverlay({
    panelRef: ref,
    underlayRef,
    onBackdropClick: state.close,
    onEscape: state.close,
  });

  // Focus the sheet itself to keep the phone keyboard closed.
  useOverlayInitialFocus(ref, {target: 'container'});

  useEffect(() => {
    setSheet(ref.current);
  }, []);

  useEffect(() => {
    const sheetElement = ref.current;
    const view = sheetElement?.ownerDocument.defaultView;
    if (!isPresent || !sheetElement || !view) {
      return;
    }

    function onPointerMove(event: PointerEvent) {
      const current = gesture.current;
      if (current.kind === 'idle' || current.pointerId !== event.pointerId) {
        return;
      }
      if (event.pointerType === 'mouse' && event.buttons === 0) {
        gesture.current = {kind: 'idle'};
        return;
      }
      const next = resolveDirection(current, event.clientY);
      if (next.kind === 'pendingDrag') {
        gesture.current = {kind: 'dragging', pointerId: next.pointerId};
        dragControls.start(event);
      } else {
        gesture.current = next;
      }
    }

    function onPointerEnd(event: PointerEvent) {
      const current = gesture.current;
      if (current.kind !== 'idle' && current.pointerId === event.pointerId) {
        gesture.current = {kind: 'idle'};
      }
    }

    function onTouchMove(event: TouchEvent) {
      const touch = event.touches[0];
      if (event.touches.length !== 1 || !touch || gesture.current.kind === 'idle') {
        return;
      }
      const next = resolveDirection(gesture.current, touch.clientY);
      gesture.current = next;
      if (next.kind === 'pendingDrag' || next.kind === 'dragging') {
        event.preventDefault();
      }
    }

    const controller = new AbortController();
    const {signal} = controller;
    view.addEventListener('pointermove', onPointerMove, {capture: true, signal});
    view.addEventListener('pointerup', onPointerEnd, {capture: true, signal});
    view.addEventListener('pointercancel', onPointerEnd, {capture: true, signal});
    // React's touchmove listener is passive, so it cannot stop native scrolling.
    sheetElement.addEventListener('touchmove', onTouchMove, {passive: false, signal});
    return () => {
      controller.abort();
      gesture.current = {kind: 'idle'};
    };
  }, [dragControls, isPresent]);

  function onPointerDown(event: ReactPointerEvent<HTMLDivElement>) {
    if (
      !isPresent ||
      !event.isPrimary ||
      event.button !== 0 ||
      !(event.target instanceof Element) ||
      !event.currentTarget.contains(event.target)
    ) {
      return;
    }
    const next = getInitialGesture(event.target, event);
    gesture.current = next;
    if (next.kind === 'dragging') {
      dragControls.start(event);
    }
  }

  return (
    // While open, the sheet owns the keyboard, like a modal. Hotkeys inside it,
    // such as a tooltip's Escape, run before the sheet closes on Escape.
    <HotkeysProvider
      scope={BOTTOM_SHEET_HOTKEY_SCOPE}
      exclusive={{allow: [ALWAYS_AVAILABLE_HOTKEY_SCOPE]}}
      enabled={isPresent}
    >
      {/* The underlay wraps the sheet so useModalOverlay does not make it inert.
          Inert elements miss hit-testing, so touches would fall through and pan
          the page, which overflow: hidden does not stop. */}
      <Container
        {...underlayProps}
        ref={underlayRef}
        data-overlay
        data-test-id="bottom-sheet-underlay"
        position="fixed"
        inset="0"
        // oxlint-disable-next-line react/todo
        css={css`
          z-index: ${theme.zIndex.modal};
          touch-action: none;
        `}
      >
        <MotionSheet
          {...label}
          id={id}
          modalProps={modalProps}
          ref={ref}
          role="dialog"
          aria-modal="true"
          tabIndex={-1}
          position="fixed"
          bottom={`max(0px, calc(100% - ${height}px))`}
          left="0"
          width="100%"
          maxHeight={`min(85dvh, ${height * 0.85}px)`}
          // oxlint-disable-next-line react/todo
          css={css`
            z-index: ${theme.zIndex.modal};
            outline: none;
            touch-action: none;
          `}
          initial={{y: '100%'}}
          animate={{y: 0}}
          exit={{y: '100%', transition: theme.motion.framer.exit.fast}}
          transition={theme.motion.framer.enter.moderate}
          drag={isPresent ? 'y' : false}
          dragControls={dragControls}
          dragListener={false}
          dragConstraints={{top: 0, bottom: 0}}
          dragElastic={{top: 0, bottom: 1}}
          onPointerDownCapture={onPointerDown}
          onDragEnd={(_event, {offset, velocity}) => {
            const sheetHeight = ref.current?.offsetHeight ?? 0;
            if (offset.y > sheetHeight / 4 || velocity.y > 500) {
              state.close();
            }
          }}
        >
          <DismissButton onDismiss={state.close} />
          {/* Tooltips outside the sheet can be inert, so they would close on hover. */}
          <TooltipContext value={{container: sheet}}>{children}</TooltipContext>
          <DismissButton onDismiss={state.close} />
        </MotionSheet>
      </Container>
    </HotkeysProvider>
  );
}
