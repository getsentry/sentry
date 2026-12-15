import type * as React from 'react';
import {
  cloneElement,
  createContext,
  isValidElement,
  useCallback,
  useContext,
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import {useTheme} from '@emotion/react';
import {
  autoUpdate,
  offset as offsetMiddleware,
  useFloating,
} from '@floating-ui/react-dom';
import {isFocusVisible} from '@react-aria/interactions';
import {mergeProps} from '@react-aria/utils';

import type {CSS} from '@sentry/scraps/cssTypes';
import type {OverlayAnchor, OverlayPlacement} from '@sentry/scraps/overlayPositioning';
import {
  anchoredStyles,
  anchorOverlay,
  arrowOverlay,
  placementMiddleware,
  shiftOverlay,
} from '@sentry/scraps/overlayPositioning';
import type {Theme} from '@sentry/scraps/theme';

import {handleOverlayKeyDown, handleTriggerKeyDown} from './hoverOverlayKeyboard';
import {useStableMergeRef} from './useStableMergeRef';

function makeDefaultMiddleware(offset: number, position: OverlayPlacement) {
  const placement = placementMiddleware(position);

  return {
    placement: placement.placement,
    middleware: [
      offsetMiddleware(offset),
      placement.middleware,
      shiftOverlay({padding: 12, crossAxis: true}),
      // Set padding to avoid the arrow reaching the side of the tooltip
      // and overflowing out of the rounded border
      arrowOverlay({padding: 4}),
      anchorOverlay,
    ],
  };
}

/**
 * How long to wait before opening the overlay.
 */
const OPEN_DELAY = 400;

/**
 * How long to wait before closing the overlay when
 * displayTimeout is set.
 */
const CLOSE_DELAY = 150;

/**
 * While one overlay is open (or was recently open), newly-hovered overlays
 * skip the open delay so the user can scan a row of triggers without paying
 * the warmup each time. The cooldown starts when the last open overlay
 * closes; if no other overlay opens within this window, the group goes cold.
 */
const SKIP_DELAY_WINDOW = 600;

type TryClose = () => boolean;

function createDelayGroup() {
  // Keep the previous overlay through its exit animation so a sibling can
  // remove it immediately.
  let tryCloseActive: TryClose | undefined;
  let warmUntil = 0;

  function close(tryClose: TryClose) {
    if (tryCloseActive === tryClose && warmUntil === Infinity) {
      warmUntil = Date.now() + SKIP_DELAY_WINDOW;
    }
  }

  return {
    close,
    isWarm: () => Date.now() < warmUntil,
    tryOpen(tryClose: TryClose) {
      if (tryCloseActive && tryCloseActive !== tryClose && !tryCloseActive()) {
        return false;
      }
      tryCloseActive = tryClose;
      warmUntil = Infinity;
      return true;
    },
    release(tryClose: TryClose) {
      if (tryCloseActive === tryClose) {
        close(tryClose);
        tryCloseActive = undefined;
      }
    },
  };
}

const DelayGroupContext = createContext(createDelayGroup());

/** Give a subtree its own hover delay and active overlay. */
export function HoverOverlayGroupProvider({children}: {children: React.ReactNode}) {
  const [group] = useState(createDelayGroup);
  return (
    <DelayGroupContext.Provider value={group}>{children}</DelayGroupContext.Provider>
  );
}

type OverlayStatus = 'idle' | 'warming' | 'open' | 'cooling' | 'dismissed';

function isVisible(status: OverlayStatus) {
  return status === 'open' || status === 'cooling';
}

type UnderlineColor = 'warning' | 'danger' | 'success' | 'muted' | 'primary';

export interface UseHoverOverlayProps {
  /**
   * className for when a wrapper is used. Does nothing using skipWrapper.
   */
  className?: string;
  /**
   * Display mode for the container element. Does nothing using skipWrapper.
   */
  containerDisplayMode?: CSS['display'];
  /**
   * Time to wait (in milliseconds) before showing the overlay
   */
  delay?: number;
  /**
   * Time in ms until the overlay is hidden. This is the time allowed for the
   * user to move their cursor into the overlay.
   */
  displayTimeout?: number;
  /**
   * Force the overlay to be visible without hovering. `true` opens
   * immediately, while `delayed` uses the normal open delay.
   */
  forceVisible?: boolean | 'delayed';
  /**
   * Offset along the main axis.
   */
  offset?: number;
  /**
   * Callback whenever the hovercard is blurred
   * See also `onHover`
   */
  onBlur?: () => void;

  /**
   * Callback whenever the hovercard is hovered
   * See also `onBlur`
   */
  onHover?: () => void;

  /**
   * Called when the trigger changes between overflowing and fitting.
   */
  onOverflowChange?: (isOverflowing: boolean) => void;

  /**
   * Position for the overlay.
   */
  position?: OverlayPlacement;

  /**
   * Only display the overlay only if the content overflows
   */
  showOnlyOnOverflow?: boolean;
  /**
   * Whether to add a dotted underline to the trigger element, to indicate the
   * presence of an overlay.
   */
  showUnderline?: boolean;
  /**
   * If child node supports ref forwarding, you can skip apply a wrapper
   */
  skipWrapper?: boolean;
  /**
   * style for when a wrapper is used. Does nothing using skipWrapper.
   */
  style?: React.CSSProperties;

  /**
   * Color of the dotted underline, if available. See also: showUnderline.
   */
  underlineColor?: UnderlineColor;
}

export function isOverflown(el: Element): boolean {
  // Safari seems to calculate scrollWidth incorrectly, causing isOverflown to always return true in some cases.
  // Adding a 2 pixel tolerance seems to account for this discrepancy.
  const tolerance =
    navigator.userAgent.includes('Safari') && !navigator.userAgent.includes('Chrome')
      ? 2
      : 0;
  return (
    // Components that truncate text in JavaScript can expose logical overflow
    // even when the rendered text fits its box.
    el.getAttribute('data-overflowing') === 'true' ||
    el.scrollWidth - el.clientWidth > tolerance ||
    Array.from(el.children).some(isOverflown)
  );
}

function maybeClearRefTimeout(ref: React.MutableRefObject<number | undefined>) {
  if (typeof ref.current === 'number') {
    window.clearTimeout(ref.current);
    ref.current = undefined;
  }
}

const tooltipUnderline = (theme: Theme, underlineColor: UnderlineColor = 'muted') =>
  ({
    textDecoration: 'underline',
    textDecorationThickness: '0.75px',
    textUnderlineOffset: '1.25px',
    textDecorationColor:
      underlineColor === 'warning'
        ? theme.tokens.content.warning
        : underlineColor === 'danger'
          ? theme.tokens.content.danger
          : underlineColor === 'success'
            ? theme.tokens.content.success
            : underlineColor === 'muted'
              ? theme.tokens.content.secondary
              : underlineColor === 'primary'
                ? theme.tokens.content.primary
                : undefined,
    textDecorationStyle: 'dotted',
  }) as const;

/**
 * A hook used to trigger a positioned overlay on hover.
 */
export function useHoverOverlay({
  className,
  style,
  delay,
  displayTimeout,
  showUnderline,
  underlineColor,
  showOnlyOnOverflow,
  onOverflowChange,
  skipWrapper,
  forceVisible,
  offset = 8,
  position = 'top',
  containerDisplayMode = 'inline-block',
  onHover,
  onBlur,
}: UseHoverOverlayProps) {
  const theme = useTheme();
  const describeById = useId();
  const group = useContext(DelayGroupContext);
  const focusedTrigger = useRef<HTMLElement | null>(null);
  const focusedElement = useRef<HTMLElement | null>(null);
  const timer = useRef<number | undefined>(undefined);
  const [status, setStatus] = useState<OverlayStatus>('idle');
  const statusRef = useRef<OverlayStatus>('idle');

  const commitStatus = useCallback((next: OverlayStatus) => {
    maybeClearRefTimeout(timer);
    statusRef.current = next;
    setStatus(next);
  }, []);

  const hasFocus = useCallback(() => focusedElement.current?.matches(':focus'), []);

  const tryClose = useCallback(() => {
    // Closing a focused trigger's overlay is safe. Removing a focused link loses focus.
    if (focusedElement.current !== focusedTrigger.current && hasFocus()) {
      return false;
    }
    commitStatus('dismissed');
    return true;
  }, [commitStatus, hasFocus]);

  useEffect(() => {
    return () => {
      maybeClearRefTimeout(timer);
      group.release(tryClose);
    };
  }, [group, tryClose]);

  const isOpen = typeof forceVisible === 'boolean' ? forceVisible : isVisible(status);

  // Fire onHover / onBlur on open/close transitions only. Read the callbacks
  // from refs so that a new callback identity on re-render does not retrigger
  // the effect (bug: previously re-fired the current-state branch whenever an
  // inline callback was passed), and skip the initial render so onBlur does
  // not fire spuriously on mount.
  const onHoverRef = useRef(onHover);
  const onBlurRef = useRef(onBlur);
  useLayoutEffect(() => {
    onHoverRef.current = onHover;
    onBlurRef.current = onBlur;
  });
  const prevIsOpenRef = useRef(isOpen);
  useEffect(() => {
    if (prevIsOpenRef.current === isOpen) {
      return;
    }
    prevIsOpenRef.current = isOpen;
    if (isOpen) {
      onHoverRef.current?.();
    } else {
      onBlurRef.current?.();
    }
  }, [isOpen]);

  // TODO: Use ref callbacks instead of holding the trigger element in state
  const [triggerElement, setTriggerElement] = useState<HTMLElement | null>(null);
  const [isOverflowing, setIsOverflowing] = useState(false);
  const isOverflowingRef = useRef(false);
  // TODO: Use a ref callback instead of holding the overlay element in state
  const [overlayElement, setOverlayElement] = useState<HTMLElement | null>(null);

  const onOverflowChangeRef = useRef(onOverflowChange);
  useLayoutEffect(() => {
    onOverflowChangeRef.current = onOverflowChange;
  });

  const updateOverflow = useCallback((element: HTMLElement | null) => {
    const nextIsOverflowing = element ? isOverflown(element) : false;
    if (isOverflowingRef.current === nextIsOverflowing) {
      return;
    }

    isOverflowingRef.current = nextIsOverflowing;
    setIsOverflowing(nextIsOverflowing);
    onOverflowChangeRef.current?.(nextIsOverflowing);
  }, []);

  const setTriggerElementRef = useCallback(
    (element: HTMLElement | null) => {
      setTriggerElement(element);
      updateOverflow(showOnlyOnOverflow ? element : null);

      if (!showOnlyOnOverflow || !element) {
        return;
      }

      const resizeObserver = new ResizeObserver(() => updateOverflow(element));
      resizeObserver.observe(element);

      const mutationObserver = new MutationObserver(() => updateOverflow(element));
      mutationObserver.observe(element, {
        attributes: true,
        characterData: true,
        childList: true,
        attributeFilter: ['data-overflowing'],
        subtree: true,
      });

      return () => {
        resizeObserver.disconnect();
        mutationObserver.disconnect();
        setTriggerElement(null);
        updateOverflow(null);
      };
    },
    [showOnlyOnOverflow, updateOverflow]
  );

  const mergeTriggerRef = useStableMergeRef(setTriggerElementRef);

  const {placement: initialPlacement, middleware} = useMemo(
    () => makeDefaultMiddleware(offset, position),
    [offset, position]
  );

  const {floatingStyles, middlewareData, placement, update} = useFloating({
    elements: {reference: triggerElement, floating: overlayElement},
    middleware,
    placement: initialPlacement,
    // Using the `transform` attribute causes our borders to get blurry
    // in chrome. See [0]. This just causes it to use `top` / `left`
    // positions, which should be fine.
    //
    // [0]: https://stackoverflow.com/questions/29543142/css3-transformation-blurry-borders
    transform: false,
    whileElementsMounted: autoUpdate,
  });

  const open = useCallback(() => {
    // Forced overlays (e.g. validation errors) are independent of siblings.
    const allowed = forceVisible !== undefined || group.tryOpen(tryClose);
    commitStatus(allowed ? 'open' : 'idle');
  }, [commitStatus, forceVisible, group, tryClose]);

  const reset = useCallback(() => {
    group.close(tryClose);
    commitStatus('idle');
  }, [commitStatus, group, tryClose]);
  const dismiss = useCallback(() => {
    group.release(tryClose);
    commitStatus('dismissed');
  }, [commitStatus, group, tryClose]);
  const onDismiss = forceVisible === true ? undefined : dismiss;

  const canOpen = useCallback(
    () => !showOnlyOnOverflow || !triggerElement || isOverflown(triggerElement),
    [showOnlyOnOverflow, triggerElement]
  );

  const handleMouseEnter = useCallback(() => {
    if (!canOpen()) {
      return;
    }
    if (
      delay === 0 ||
      process.env.NODE_ENV === 'test' ||
      group.isWarm() ||
      isVisible(statusRef.current)
    ) {
      open();
      return;
    }
    commitStatus('warming');
    timer.current = window.setTimeout(open, delay ?? OPEN_DELAY);
  }, [canOpen, delay, group, open, commitStatus]);

  const handleMouseLeave = useCallback(() => {
    if (hasFocus()) {
      return;
    }
    if (!isVisible(statusRef.current)) {
      reset();
      return;
    }
    commitStatus('cooling');
    timer.current = window.setTimeout(reset, displayTimeout ?? CLOSE_DELAY);
  }, [displayTimeout, commitStatus, hasFocus, reset]);

  const handleFocus = useCallback(
    (event: React.FocusEvent<HTMLElement>) => {
      if (canOpen()) {
        focusedElement.current = event.target;
        open();
      }
    },
    [canOpen, open]
  );

  const handleBlur = useCallback(() => {
    focusedElement.current = null;
    handleMouseLeave();
  }, [handleMouseLeave]);

  const previousForceVisibleRef = useRef<boolean | 'delayed' | undefined>(undefined);
  useEffect(() => {
    const wasDelayed = previousForceVisibleRef.current === 'delayed';

    if (forceVisible === 'delayed' && !wasDelayed) {
      handleMouseEnter();
    } else if (forceVisible !== 'delayed' && wasDelayed) {
      handleMouseLeave();
    }

    previousForceVisibleRef.current = forceVisible;
  }, [forceVisible, handleMouseEnter, handleMouseLeave]);

  /**
   * Wraps the passed in react elements with a container that has the proper
   * event handlers to trigger the overlay.
   *
   * If skipWrapper is used the passed element will be cloned and the events
   * will be assigned to that element.
   */
  const wrapTrigger = useCallback(
    (triggerChildren: React.ReactNode) => {
      const shouldInteract =
        !showOnlyOnOverflow ||
        isOverflowing ||
        forceVisible === true ||
        forceVisible === 'delayed';
      const providedProps = {
        // !!These props are always overridden!!
        'aria-describedby': shouldInteract ? describeById : undefined,
        ref: setTriggerElementRef,
        // The following props are composed from the componentProps trigger props
        onFocus(event: React.FocusEvent<HTMLElement>) {
          // The trigger may wrap the control that received focus.
          focusedTrigger.current = event.target;
          if (isFocusVisible()) {
            handleFocus(event);
          } else {
            handleMouseEnter();
          }
        },
        onBlur: handleBlur,
        onKeyDown(event: React.KeyboardEvent<HTMLElement>) {
          if (isOpen && overlayElement) {
            handleTriggerKeyDown(event, overlayElement, onDismiss);
          }
        },
        onPointerEnter: handleMouseEnter,
        onPointerLeave: handleMouseLeave,
      };

      // Use the `type` property of the react instance to detect whether we have
      // a basic element (type=string) or a class/function component
      // (type=function or object). Because we can't rely on the child element
      // implementing forwardRefs we wrap it with a span tag for the ref
      if (
        isValidElement<
          React.HTMLAttributes<HTMLElement> & React.RefAttributes<HTMLElement>
        >(triggerChildren) &&
        (skipWrapper || typeof triggerChildren.type === 'string')
      ) {
        const triggerRef = mergeTriggerRef(triggerChildren.props.ref);

        if (showUnderline) {
          const triggerStyle = {
            ...triggerChildren.props.style,
            ...tooltipUnderline(theme, underlineColor),
          };

          return cloneElement(
            triggerChildren,
            Object.assign(mergeProps(triggerChildren.props, providedProps), {
              ref: triggerRef,
              style: triggerStyle,
            })
          );
        }

        // Basic DOM nodes can be cloned and have more props applied.
        return cloneElement(
          triggerChildren,
          Object.assign(mergeProps(triggerChildren.props, providedProps), {
            ref: triggerRef,
            style: triggerChildren.props.style,
          })
        );
      }

      const containerProps = Object.assign(providedProps, {
        style: {
          ...(showUnderline ? tooltipUnderline(theme, underlineColor) : {}),
          ...(containerDisplayMode ? {display: containerDisplayMode} : {}),
          maxWidth: '100%',
          ...style,
        },
        className,
      });

      // Using an inline-block solves the container being smaller
      // than the elements it is wrapping
      return <span {...containerProps}>{triggerChildren}</span>;
    },
    [
      className,
      containerDisplayMode,
      handleFocus,
      handleBlur,
      isOpen,
      overlayElement,
      onDismiss,
      handleMouseEnter,
      handleMouseLeave,
      showUnderline,
      showOnlyOnOverflow,
      skipWrapper,
      describeById,
      forceVisible,
      style,
      theme,
      underlineColor,
      isOverflowing,
      setTriggerElementRef,
      mergeTriggerRef,
    ]
  );

  useEffect(() => {
    if (showOnlyOnOverflow && !isOverflowing) {
      // oxlint-disable-next-line react/set-state-in-effect
      reset();
    }
  }, [showOnlyOnOverflow, isOverflowing, reset]);

  const anchor: OverlayAnchor | undefined = middlewareData.anchor;
  const overlayProps = useMemo(() => {
    return {
      id: describeById,
      ref: setOverlayElement,
      style: anchoredStyles(floatingStyles, anchor),
      onFocus: handleFocus,
      onBlur: handleBlur,
      onKeyDown(event: React.KeyboardEvent<HTMLElement>) {
        const trigger = focusedTrigger.current ?? triggerElement;
        if (isOpen && trigger) {
          handleOverlayKeyDown(event, trigger, onDismiss);
        }
      },
      onMouseEnter: handleMouseEnter,
      onMouseLeave: handleMouseLeave,
    };
  }, [
    describeById,
    setOverlayElement,
    floatingStyles,
    anchor,
    handleFocus,
    handleBlur,
    isOpen,
    triggerElement,
    onDismiss,
    handleMouseEnter,
    handleMouseLeave,
  ]);

  const arrowData = middlewareData.arrow;
  const arrowProps = useMemo(() => {
    return {
      style: {
        position: 'absolute',
        ...(arrowData?.x !== undefined && {left: `${arrowData.x}px`}),
        ...(arrowData?.y !== undefined && {top: `${arrowData.y}px`}),
      } satisfies React.CSSProperties,
      placement,
    };
  }, [arrowData, placement]);

  return {
    wrapTrigger,
    isOpen,
    // Skip the exit animation on keyboard dismissal or sibling takeover.
    snapClosed: !isOpen && status === 'dismissed',
    overlayProps,
    arrowProps,
    placement,
    arrowData,
    update,
    reset,
  };
}
