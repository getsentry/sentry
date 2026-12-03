import type {ReactNode} from 'react';
import {toast as sonnerToast} from 'sonner';

import {checkOverlayHostMounted} from '../overlayHosts';

import {Toast} from './toast';
import type {ToastOptions, ToastVariant} from './types';

type ToastId = string | number;

const activeToastIds = new Map<ToastVariant, Set<ToastId>>();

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
        sonnerToast.dismiss(toastId);
      }
    }
    activeToastIds.delete(activeVariant);
  }
}

function show(variant: ToastVariant, message: ReactNode, options: ToastOptions = {}) {
  checkOverlayHostMounted('ToastProvider', 'toast()');
  const {action, duration, id, onDismiss} = options;

  dismissOtherVariants(variant, id);

  const toastId = sonnerToast.custom(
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
      ...(id === undefined ? {} : {id}),
    }
  );

  const ids = activeToastIds.get(variant) ?? new Set<ToastId>();
  ids.add(toastId);
  activeToastIds.set(variant, ids);

  return toastId;
}

/**
 * Shows a toast. Call it directly for a default toast, as in `toast('Saved')`,
 * or use a method for a specific variant.
 */
export const toast = Object.assign(
  (message: ReactNode, options?: ToastOptions) => show('default', message, options),
  {
    success: (message: ReactNode, options?: ToastOptions) =>
      show('success', message, options),
    error: (message: ReactNode, options?: ToastOptions) =>
      show('error', message, options),
    loading: (message: ReactNode, options?: ToastOptions) =>
      show('loading', message, options),
    message: (message: ReactNode, options?: ToastOptions) =>
      show('default', message, options),
    /** Dismisses every toast. */
    dismiss: () => {
      activeToastIds.clear();
      return sonnerToast.dismiss();
    },
  }
);
