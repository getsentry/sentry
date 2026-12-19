import {motion, type MotionProps} from 'motion/react';

import {Container} from '@sentry/scraps/layout';

// Quick, with a slight bounce. Where the user asks for reduced motion, only
// the fade is left.
const TRANSITION = {
  type: 'spring',
  duration: 0.25,
  bounce: 0.3,
  opacity: {duration: 0.15, ease: 'easeOut'},
} satisfies MotionProps['transition'];

/**
 * For a step as the user reaches it: a fade with a slight rise.
 */
export const appear = {
  initial: {opacity: 0, y: 4, scale: 0.98},
  animate: {opacity: 1, y: 0, scale: 1},
  exit: {opacity: 0, y: -4, scale: 0.98},
  transition: TRANSITION,
} satisfies MotionProps;

/**
 * For cards beside the step: they slide in from the right, and back out.
 */
export const slideIn = {
  initial: {opacity: 0, x: 24},
  animate: {opacity: 1, x: 0},
  exit: {opacity: 0, x: 24},
  transition: TRANSITION,
} satisfies MotionProps;

export const MotionContainer = motion.create(Container);
