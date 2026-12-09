import {useEffect, useRef, useState, type PointerEvent, type ReactNode} from 'react';
import {css, useTheme} from '@emotion/react';
import {
  DismissButton,
  Overlay,
  useModalOverlay,
  type ModalOverlayAria,
} from '@react-aria/overlays';
import {focusWithoutScrolling, useViewportSize} from '@react-aria/utils';
import {useOverlayTriggerState, type OverlayTriggerState} from '@react-stately/overlays';
import {AnimatePresence, motion, useDragControls, useIsPresent} from 'framer-motion';

import {Backdrop} from '@sentry/scraps/backdrop';
import {Container, Flex, Stack, type StackProps} from '@sentry/scraps/layout';
import {TooltipContext} from '@sentry/scraps/tooltip';

export type BottomSheetProps = {
  children: ReactNode;
  isOpen: boolean;
  /** Called when the sheet asks to close, for example on Escape or a drag down. */
  onOpenChange: (isOpen: boolean) => void;
  id?: string;
  /** Set to false when the content provides its own scroll area. */
  scrollContent?: boolean;
} & (
  | {'aria-label': string; 'aria-labelledby'?: never}
  | {'aria-labelledby': string; 'aria-label'?: never}
);

type BottomSheetPanelProps = StackProps & {
  onHandlePointerDown?: (event: PointerEvent<HTMLDivElement>) => void;
  scrollContent?: boolean;
};

/** The sheet's visual surface, without positioning or dialog behavior. */
export function BottomSheetPanel({
  children,
  onHandlePointerDown,
  scrollContent = true,
  ...props
}: BottomSheetPanelProps) {
  const theme = useTheme();

  return (
    <Stack
      background="overlay"
      borderColor="primary"
      radius="xl xl 0 0"
      overflow="hidden"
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
        align="center"
        justify="center"
        minHeight="44px"
        onPointerDown={onHandlePointerDown}
        css={css`
          cursor: grab;
          touch-action: none;

          &:active {
            cursor: grabbing;
          }
        `}
      >
        <Container width="32px" height="4px" radius="full" background="tertiary" />
      </Flex>
      {scrollContent ? (
        <Container overflow="auto" overscrollBehavior="contain" minHeight="0">
          {children}
        </Container>
      ) : (
        children
      )}
    </Stack>
  );
}

// Focus the dialog, not its first input, so phones don't open the keyboard.
// Call it from an effect: Overlay's FocusScope registers in a layout effect,
// and a parent FocusScope, like a blocking drawer's, pulls focus back until
// then. Don't use focusSafely: it defers keyboard (virtual) clicks until after
// useModalOverlay makes the page inert, which drops focus to the body.
function focusSheet(sheet: HTMLDivElement | null) {
  if (sheet && !sheet.contains(sheet.ownerDocument.activeElement)) {
    focusWithoutScrolling(sheet);
  }
}

const MotionSheet = motion.create(
  ({
    modalProps,
    ...props
  }: BottomSheetPanelProps & Pick<ModalOverlayAria, 'modalProps'>) => (
    <BottomSheetPanel {...props} {...modalProps} />
  )
);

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
      <SheetContent {...props} />
    </Overlay>
  );
}

function SheetContent({children, id, scrollContent, state, ...label}: SheetContentProps) {
  const ref = useRef<HTMLDivElement>(null);
  const [sheet, setSheet] = useState<HTMLDivElement | null>(null);
  const theme = useTheme();
  const {height} = useViewportSize();
  const isPresent = useIsPresent();
  const dragControls = useDragControls();

  const {modalProps, underlayProps} = useModalOverlay(
    {isDismissable: isPresent, isKeyboardDismissDisabled: !isPresent},
    state,
    ref
  );

  useEffect(() => {
    focusSheet(ref.current);
    setSheet(ref.current);
  }, []);

  return (
    // The underlay wraps the sheet so useModalOverlay does not make it inert.
    // Inert elements miss hit-testing, so touches would fall through and pan
    // the page, which overflow: hidden does not stop.
    <Container
      {...underlayProps}
      data-overlay
      data-test-id="bottom-sheet-underlay"
      position="fixed"
      inset="0"
      css={css`
        z-index: ${theme.zIndex.modal};
        touch-action: none;
      `}
    >
      <Backdrop aria-hidden="true" zIndex="modal" />
      <MotionSheet
        {...label}
        id={id}
        modalProps={modalProps}
        ref={ref}
        role="dialog"
        aria-modal="true"
        tabIndex={-1}
        scrollContent={scrollContent}
        position="fixed"
        bottom={`max(0px, calc(100% - ${height}px))`}
        left="0"
        width="100%"
        maxHeight={`min(85dvh, ${height * 0.85}px)`}
        css={css`
          z-index: ${theme.zIndex.modal};
          outline: none;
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
        onHandlePointerDown={event => {
          // Keep the browser from moving focus during the drag. The focus scope
          // could otherwise move it to the first input and open the keyboard.
          event.preventDefault();
          dragControls.start(event);
        }}
        onDragEnd={(_event, {offset, velocity}) => {
          const sheetHeight = ref.current?.offsetHeight ?? 0;
          if (offset.y > sheetHeight / 4 || velocity.y > 500) {
            state.close();
          }
        }}
      >
        <DismissButton onDismiss={state.close} />
        {/* Tooltips outside the sheet are inert, so they would close on hover. */}
        <TooltipContext value={{container: sheet}}>{children}</TooltipContext>
        <DismissButton onDismiss={state.close} />
      </MotionSheet>
    </Container>
  );
}
