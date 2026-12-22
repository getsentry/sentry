import {useEffect, useEffectEvent, useRef, type RefObject} from 'react';
import {announce} from '@react-aria/live-announcer';
import {
  ariaHideOutside,
  useOverlay,
  useOverlayFocusContain,
  usePreventScroll,
  useUNSAFE_PortalContext,
  type ModalOverlayAria,
} from '@react-aria/overlays';
import {useIsPresent} from 'motion/react';

import {useOverlayContext} from '@sentry/scraps/overlayContext';

const LIVE_REGIONS =
  '[role="status"], [role="alert"], [aria-live="polite"], [aria-live="assertive"]';
const HIDDEN = '[aria-hidden="true"], [inert]';
// Screen readers drop a message that arrives together with a focus change.
const ANNOUNCE_AFTER_FOCUS_MS = 500;

/**
 * Screen readers ignore a live region that changes while a modal hides it, such
 * as a status set by the action that closes the modal. Call this when the modal
 * opens, and the function it returns just before the page is shown again.
 */
function trackHiddenLiveRegions() {
  const textBefore = new Map<Element, string | null>();
  for (const region of document.querySelectorAll(LIVE_REGIONS)) {
    textBefore.set(region, region.textContent);
  }

  return () => {
    const missed = [...document.querySelectorAll(LIVE_REGIONS)].filter(
      region =>
        region.closest(HIDDEN) &&
        region.textContent &&
        region.textContent !== textBefore.get(region)
    );
    if (missed.length === 0) {
      return;
    }
    setTimeout(() => {
      for (const region of missed) {
        // An outer modal may still hide the region. It announces the change itself.
        if (region.isConnected && region.textContent && !region.closest(HIDDEN)) {
          announce(region.textContent, 'polite');
        }
      }
    }, ANNOUNCE_AFTER_FOCUS_MS);
  };
}

interface ModalOverlayOptions {
  panelRef: RefObject<HTMLElement | null>;
  underlayRef: RefObject<HTMLElement | null>;
  onBackdropClick?: (element: HTMLElement) => void;
  onEscape?: () => void;
}

export function useModalOverlay({
  panelRef,
  underlayRef,
  onBackdropClick,
  onEscape,
}: ModalOverlayOptions): ModalOverlayAria {
  const isPresent = useIsPresent();
  const {getAppElement} = useOverlayContext();
  const {getContainer} = useUNSAFE_PortalContext();
  // React Aria uses one onClose for both interactions. Record the target
  // before it calls onClose so the modal can report why it closed.
  const backdropTarget = useRef<HTMLElement | null>(null);
  const {overlayProps, underlayProps} = useOverlay(
    {
      isOpen: isPresent,
      isDismissable: !!onBackdropClick,
      isKeyboardDismissDisabled: !isPresent || !onEscape,
      // React Aria stops propagation for matching presses. Leave tooltips and
      // browser extension prompts alone, even when they are outside the panel.
      shouldCloseOnInteractOutside(element) {
        if (element !== underlayRef.current) {
          return false;
        }
        backdropTarget.current = underlayRef.current;
        return true;
      },
      onClose() {
        if (backdropTarget.current) {
          onBackdropClick?.(backdropTarget.current);
        } else {
          onEscape?.();
        }
      },
    },
    panelRef
  );
  usePreventScroll({isDisabled: !isPresent});
  useOverlayFocusContain();

  const hideBackground = useEffectEvent((overlay: HTMLElement) => {
    // Inside another overlay, the background is the rest of its portal
    // container. Without a root, hide the page from assistive technology only.
    const root = getContainer?.() ?? getAppElement?.();
    const announceMissed = trackHiddenLiveRegions();
    const showBackground = ariaHideOutside(
      [overlay],
      root ? {root, shouldUseInert: true} : undefined
    );
    return () => {
      announceMissed();
      showBackground();
    };
  });

  useEffect(() => {
    const overlay = underlayRef.current;
    if (!isPresent || !overlay) {
      return;
    }
    return hideBackground(overlay);
  }, [isPresent, underlayRef]);

  return {
    modalProps: {
      ...overlayProps,
      onKeyDown(event) {
        if (event.defaultPrevented || event.key !== 'Escape') {
          return;
        }
        backdropTarget.current = null;
        overlayProps.onKeyDown?.(event);
      },
    },
    underlayProps,
  };
}
