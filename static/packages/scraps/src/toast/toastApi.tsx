import type {ReactNode} from 'react';

import {checkOverlayHostMounted} from '../overlayHosts';

import {hasRequestedSonner, withSonnerToast} from './sonnerRuntime';
import {Toast} from './toast';
import type {ToastOptions, ToastVariant} from './types';

type ToastId = string | number;

const activeToastIds = new Map<ToastVariant, Set<ToastId>>();
let generatedToastIds = 0;

function removeActiveToast(variant: ToastVariant, toastId: ToastId) {
  const ids = activeToastIds.get(variant);
  ids?.delete(toastId);

  if (ids?.size === 0) {
    activeToastIds.delete(variant);
  }
}

function dismissOtherVariants(variant: ToastVariant, toastIdToUpdate?: ToastId) {
  for (const [activeVariant, ids] of activeToastIds) {
    if (activeVariant === variant) {
      continue;
    }

    for (const toastId of ids) {
      if (toastId !== toastIdToUpdate) {
        withSonnerToast(sonnerToast => sonnerToast.dismiss(toastId));
      }
    }
    activeToastIds.delete(activeVariant);
  }
}

function show(variant: ToastVariant, message: ReactNode, options: ToastOptions = {}) {
  checkOverlayHostMounted('ToastProvider', 'toast()');
  const {action, duration, id, onDismiss} = options;

  dismissOtherVariants(variant, id);

  // Sonner loads on the first toast, so the id is assigned here instead of by sonner.
  const toastId = id ?? `scraps-toast-${++generatedToastIds}`;

  withSonnerToast(sonnerToast =>
    sonnerToast.custom(
      renderedToastId => (
        <Toast
          variant={variant}
          message={message}
          action={action}
          onDismiss={() => sonnerToast.dismiss(renderedToastId)}
        />
      ),
      {
        duration,
        onDismiss: dismissedToast => {
          removeActiveToast(variant, dismissedToast.id);
          onDismiss?.();
        },
        onAutoClose: dismissedToast => {
          removeActiveToast(variant, dismissedToast.id);
          onDismiss?.();
        },
        id: toastId,
      }
    )
  );

  const ids = activeToastIds.get(variant) ?? new Set<ToastId>();
  ids.add(toastId);
  activeToastIds.set(variant, ids);

  return toastId;
}

export const toast = {
  success: (message: ReactNode, options?: ToastOptions) =>
    show('success', message, options),
  error: (message: ReactNode, options?: ToastOptions) => show('error', message, options),
  loading: (message: ReactNode, options?: ToastOptions) =>
    show('loading', message, options),
  message: (message: ReactNode, options?: ToastOptions) =>
    show('default', message, options),
  /** Dismisses every toast. */
  dismiss: () => {
    activeToastIds.clear();
    // Nothing to dismiss, and no reason to fetch sonner, before the first toast.
    if (hasRequestedSonner()) {
      withSonnerToast(sonnerToast => sonnerToast.dismiss());
    }
  },
};
