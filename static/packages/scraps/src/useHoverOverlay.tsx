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
import {useHotkeys} from '@sentry/scraps/hotkey';
import type {OverlayAnchor, OverlayPlacement} from '@sentry/scraps/overlayPositioning';
import {
  anchoredStyles,
  anchorOverlay,
  arrowOverlay,
  placementMiddleware,
  shiftOverlay,
} from '@sentry/scraps/overlayPositioning';
import type {Theme} from '@sentry/scraps/theme';

import {
  getFocusTarget,
  handleOverlayTab,
  handleTriggerTab,
  hasTabbable,
} from './hoverOverlayKeyboard';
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

// A delay group tracks whether any overlay inside it is currently (or was
// recently) open. Reading/writing these fields at hover events is intentional
// — we don't need (and don't want) React re-renders driven by this state;
// consumers only read it at the moment of a HOVER transition. Open-listeners
// exist so siblings can snap-close mid-exit-animation when another overlay
// takes over.
type OpenListener = (origin: symbol) => void;

interface DelayGroup {
  coolDownTimer: number | undefined;
  isWarm: boolean;
  openListeners: Set<OpenListener>;
}

function createDelayGroup(): DelayGroup {
  return {isWarm: false, coolDownTimer: undefined, openListeners: new Set()};
}

// Default group used when no <HoverOverlayGroupProvider> is present. In
// production the whole app shares this group — which is what we want, since
// tooltip delay semantics are naturally global.
const defaultDelayGroup = createDelayGroup();

const DelayGroupContext = createContext(defaultDelayGroup);

/**
 * Scopes a delay group to a React subtree. Overlays inside the provider share
 * warmth and snap-close coordination only with each other. Intended for tests
 * (each `render()` gets a fresh group automatically) and any future scenario
 * that needs isolated groups (e.g. a fullscreen modal).
 */
export function HoverOverlayGroupProvider({children}: {children: React.ReactNode}) {
  const [group] = useState(createDelayGroup);
  useEffect(() => {
    return () => {
      if (group.coolDownTimer !== undefined) {
        window.clearTimeout(group.coolDownTimer);
      }
    };
  }, [group]);
  return (
    <DelayGroupContext.Provider value={group}>{children}</DelayGroupContext.Provider>
  );
}

function warmUpGroup(group: DelayGroup, origin: symbol) {
  if (group.coolDownTimer !== undefined) {
    window.clearTimeout(group.coolDownTimer);
    group.coolDownTimer = undefined;
  }
  group.isWarm = true;
  for (const listener of group.openListeners) {
    listener(origin);
  }
}

function startGroupCoolDown(group: DelayGroup) {
  // In test mode the open path bypasses the warm-up delay entirely, so a
  // cooldown timer would only serve to leak onto the default group (which has
  // no provider cleaning it up). Match the open-path bypass and no-op here.
  if (process.env.NODE_ENV === 'test') {
    group.isWarm = false;
    return;
  }
  if (group.coolDownTimer !== undefined) {
    window.clearTimeout(group.coolDownTimer);
  }
  group.coolDownTimer = window.setTimeout(() => {
    group.isWarm = false;
    group.coolDownTimer = undefined;
  }, SKIP_DELAY_WINDOW);
}

type OverlayStatus = 'idle' | 'warming' | 'open' | 'cooling';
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
  const triggerId = useId();
  const group = useContext(DelayGroupContext);
  // Stable identity for this instance — used by warmUpGroup to tell each
  // listener whether it's the one that just opened (skip self-close) or a
  // sibling that should snap shut.
  const selfTokenRef = useRef(Symbol('hoverOverlay'));

  const [status, setStatus] = useState<OverlayStatus>('idle');
  const statusRef = useRef<OverlayStatus>('idle');
  // When another overlay in the group opens while we are closing (or already
  // closed-but-still-animating-out), we snap-close rather than letting the
  // exit animation trail alongside the incoming overlay.
  const [snapClosed, setSnapClosed] = useState(false);
  // Tracks whether this overlay may currently be on-screen or mid-exit-
  // animation. Used to skip snap-close bookkeeping for idle overlays that
  // have never been hovered — in pages with many siblings (tables of
  // tooltips) this keeps warmUpGroup O(visible) instead of O(N).
  const mayBeAnimatingOutRef = useRef(false);
  const commitStatus = useCallback((next: OverlayStatus) => {
    statusRef.current = next;
    setStatus(next);
    if (next === 'open' || next === 'warming') {
      setSnapClosed(false);
    }
    if (next === 'open') {
      mayBeAnimatingOutRef.current = true;
    }
  }, []);

  // TODO: Use a ref callback instead of holding the overlay element in state
  const [overlayElement, setOverlayElement] = useState<HTMLElement | null>(null);
  // An overlay with tabbable content is a non-modal dialog named by its
  // trigger, because a tooltip never receives focus. Null means tooltip.
  const [dialogLabelledBy, setDialogLabelledBy] = useState<string | null>(null);

  // Subscribe to group-open events. Only overlays that are currently visible
  // or mid-exit-animation need to snap shut — idle overlays that have never
  // opened have nothing to unmount. When snapping a 'cooling' overlay, also
  // cancel its pending hide timer so the delayed startGroupCoolDown doesn't
  // fire against the newly-warm group.
  //
  // forceVisible tooltips are explicitly decoupled from hover state — e.g.
  // form-field validation errors anchored to a warning icon. They must not
  // be snap-closed when another overlay in the group opens.
  useEffect(() => {
    if (forceVisible !== undefined && forceVisible !== false) {
      return;
    }
    const listener: OpenListener = origin => {
      // Skip the overlay that's itself opening — identify by reference rather
      // than by status, since rapid hover transitions can leave a sibling in
      // 'open' before its leave event has been processed.
      if (origin === selfTokenRef.current) {
        return;
      }
      if (!mayBeAnimatingOutRef.current || overlayElement?.matches(':focus-within')) {
        return;
      }
      maybeClearRefTimeout(openTimerRef);
      maybeClearRefTimeout(hideTimerRef);
      if (statusRef.current !== 'idle') {
        commitStatus('idle');
      }
      mayBeAnimatingOutRef.current = false;
      setSnapClosed(true);
    };
    group.openListeners.add(listener);
    return () => {
      group.openListeners.delete(listener);
    };
  }, [group, forceVisible, commitStatus, overlayElement]);

  const isOpen =
    forceVisible === true
      ? true
      : forceVisible === false
        ? false
        : status === 'open' || status === 'cooling';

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
  const focusedTrigger = useRef<HTMLElement | null>(null);
  const [isOverflowing, setIsOverflowing] = useState(false);
  const isOverflowingRef = useRef(false);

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

  // Runs in the commit that mounts the overlay, so the role is settled before
  // a screen reader reads the focused trigger.
  const setOverlayElementRef = useCallback(
    (element: HTMLElement | null) => {
      setOverlayElement(element);
      if (!element) {
        return;
      }

      const detect = () =>
        setDialogLabelledBy(
          hasTabbable(element) ? triggerElement?.id || triggerId : null
        );
      detect();

      const observer = new MutationObserver(detect);
      observer.observe(element, {
        attributes: true,
        attributeFilter: [
          'contenteditable',
          'disabled',
          'hidden',
          'href',
          'inert',
          'tabindex',
        ],
        childList: true,
        subtree: true,
      });
      return () => {
        observer.disconnect();
        setOverlayElement(null);
      };
    },
    [triggerElement, triggerId]
  );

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

  const openTimerRef = useRef<number | undefined>(undefined);
  const hideTimerRef = useRef<number | undefined>(undefined);

  useEffect(() => {
    return () => {
      maybeClearRefTimeout(openTimerRef);
      maybeClearRefTimeout(hideTimerRef);
    };
  }, []);

  const handleMouseEnter = useCallback(
    (immediate?: boolean) => {
      if (showOnlyOnOverflow && triggerElement && !isOverflown(triggerElement)) {
        return;
      }

      maybeClearRefTimeout(openTimerRef);
      maybeClearRefTimeout(hideTimerRef);

      // Re-entering an already-visible trigger (e.g. during the cooling grace
      // window, or a nested hover target): keep it open.
      if (statusRef.current === 'open' || statusRef.current === 'cooling') {
        commitStatus('open');
        warmUpGroup(group, selfTokenRef.current);
        return;
      }

      // Skip the warmup delay if the caller asked for instant open, we're in a
      // test environment, or the delay-group is already warm from a recently
      // open overlay.
      if (immediate || delay === 0 || process.env.NODE_ENV === 'test' || group.isWarm) {
        commitStatus('open');
        warmUpGroup(group, selfTokenRef.current);
        return;
      }

      commitStatus('warming');
      // oxlint-disable-next-line react/immutability
      openTimerRef.current = window.setTimeout(() => {
        commitStatus('open');
        warmUpGroup(group, selfTokenRef.current);
      }, delay ?? OPEN_DELAY);
    },
    [delay, showOnlyOnOverflow, triggerElement, commitStatus, group]
  );

  const handleMouseLeave = useCallback(() => {
    if (overlayElement?.matches(':focus-within')) {
      return;
    }

    maybeClearRefTimeout(openTimerRef);
    maybeClearRefTimeout(hideTimerRef);

    // If we never made it to 'open' (still warming or already idle), cancel
    // the pending open — no cooldown starts because the group was never warmed
    // by this instance.
    if (statusRef.current !== 'open' && statusRef.current !== 'cooling') {
      commitStatus('idle');
      return;
    }

    commitStatus('cooling');
    // oxlint-disable-next-line react/immutability
    hideTimerRef.current = window.setTimeout(() => {
      commitStatus('idle');
      startGroupCoolDown(group);
    }, displayTimeout ?? CLOSE_DELAY);
  }, [displayTimeout, commitStatus, group, overlayElement]);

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

  // A forced-open portal stays in the tab order. Redirecting Tab would revisit it.
  const shouldHandleTab = isOpen && forceVisible !== true;

  /**
   * Wraps the passed in react elements with a container that has the proper
   * event handlers to trigger the overlay.
   *
   * If skipWrapper is used the passed element will be cloned and the events
   * will be assigned to that element.
   */
  const wrapTrigger = useCallback(
    (triggerChildren: React.ReactNode) => {
      const providedProps = {
        // !!These props are always overridden!!
        'aria-describedby': isOpen ? describeById : undefined,
        'aria-controls': isOpen && dialogLabelledBy ? describeById : undefined,
        'aria-expanded': dialogLabelledBy ? isOpen : undefined,
        ref: setTriggerElementRef,
        // The following props are composed from the componentProps trigger props
        // Keyboard focus skips the delay so the description exists when a
        // screen reader reads it, as in React Aria's useTooltipTrigger
        onFocus(event: React.FocusEvent<HTMLElement>) {
          focusedTrigger.current = event.target;
          handleMouseEnter(isFocusVisible());
        },
        onKeyDown(event: React.KeyboardEvent) {
          if (shouldHandleTab && overlayElement) {
            handleTriggerTab(event, overlayElement);
          }
        },
        onBlur: handleMouseLeave,
        onPointerEnter: () => handleMouseEnter(),
        onPointerLeave: handleMouseLeave,
      };
      // Name the dialog after the trigger without replacing an existing id.
      const triggerIdProps = dialogLabelledBy === triggerId ? {id: triggerId} : {};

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
              ...triggerIdProps,
              ref: triggerRef,
              style: triggerStyle,
            })
          );
        }

        // Basic DOM nodes can be cloned and have more props applied.
        return cloneElement(
          triggerChildren,
          Object.assign(mergeProps(triggerChildren.props, providedProps), {
            ...triggerIdProps,
            ref: triggerRef,
            style: triggerChildren.props.style,
          })
        );
      }

      const containerProps = Object.assign(providedProps, triggerIdProps, {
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
      dialogLabelledBy,
      handleMouseEnter,
      handleMouseLeave,
      isOpen,
      overlayElement,
      shouldHandleTab,
      showUnderline,
      skipWrapper,
      describeById,
      triggerId,
      style,
      theme,
      underlineColor,
      setTriggerElementRef,
      mergeTriggerRef,
    ]
  );

  const reset = useCallback(() => {
    maybeClearRefTimeout(openTimerRef);
    maybeClearRefTimeout(hideTimerRef);
    const wasVisible = statusRef.current === 'open' || statusRef.current === 'cooling';
    commitStatus('idle');
    if (wasVisible) {
      startGroupCoolDown(group);
    }
  }, [commitStatus, group]);

  const dismiss = useCallback(() => {
    reset();
    // Remove the portal from the tab order before the next key press.
    setSnapClosed(true);
  }, [reset]);

  const getTrigger = useCallback(
    () => triggerElement && getFocusTarget(triggerElement, focusedTrigger.current),
    [triggerElement]
  );

  function onEscape() {
    if (overlayElement?.matches(':focus-within')) {
      getTrigger()?.focus();
      dismiss();
    } else {
      reset();
    }
  }

  // Forced overlays are the caller's to close, and cooling ones are already
  // leaving, so Escape goes to whatever took focus
  const isDismissable = status === 'open' && typeof forceVisible !== 'boolean';
  // Capture so an open overlay takes Escape before an enclosing modal or
  // drawer closes itself.
  useHotkeys(
    [{hotkey: 'Escape', callback: onEscape, options: {enabled: isDismissable}}],
    {capture: true, stopPropagation: true, ignoreInputs: false, preventDefault: false}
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
      role: dialogLabelledBy ? 'dialog' : 'tooltip',
      'aria-labelledby': dialogLabelledBy ?? undefined,
      ref: setOverlayElementRef,
      style: anchoredStyles(floatingStyles, anchor),
      onFocus: () => handleMouseEnter(true),
      onBlur(event: React.FocusEvent<HTMLElement>) {
        if (!event.currentTarget.matches(':hover')) {
          handleMouseLeave();
        }
      },
      onKeyDown(event: React.KeyboardEvent<HTMLElement>) {
        if (shouldHandleTab) {
          handleOverlayTab(event, getTrigger, dismiss);
        }
      },
      onMouseEnter: () => handleMouseEnter(),
      onMouseLeave: handleMouseLeave,
    };
  }, [
    describeById,
    dialogLabelledBy,
    setOverlayElementRef,
    floatingStyles,
    anchor,
    getTrigger,
    shouldHandleTab,
    dismiss,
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
    // True when another overlay took over while this one was closing —
    // consumers should render null (bypassing any exit animation) so the
    // incoming overlay doesn't trail alongside a fading-out sibling.
    snapClosed,
    overlayProps,
    arrowProps,
    placement,
    arrowData,
    update,
    reset,
  };
}
