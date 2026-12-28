import {useMedia} from '@sentry/scraps/useMedia';

/**
 * Phones and tablets have date and time pickers that people already know and that are
 * easier to use by touch, so the inputs open those instead.
 */
export function useHasPlatformPicker() {
  return useMedia('(pointer: coarse)');
}
