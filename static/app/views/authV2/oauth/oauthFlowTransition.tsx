import type {ReactNode} from 'react';
import {useTheme} from '@emotion/react';
import {AnimatePresence, motion} from 'motion/react';

import {Stack} from '@sentry/scraps/layout';
import {useDimensions} from '@sentry/scraps/useDimensions';

const slideOffsets = {
  down: {enter: {y: -10}, exit: {y: 10}},
  left: {enter: {x: 20}, exit: {x: -20}},
  right: {enter: {x: -20}, exit: {x: 20}},
};

type SlideDirection = keyof typeof slideOffsets;

const slideVariants = {
  exit: (direction: SlideDirection) => ({opacity: 0, ...slideOffsets[direction].exit}),
};

export function OAuthFlowTransition({
  children,
  direction = 'down',
  onEntered,
  step,
}: {
  children: ReactNode;
  step: string;
  direction?: SlideDirection;
  onEntered?: () => void;
}) {
  const theme = useTheme();
  const {ref, height} = useDimensions();
  return (
    <MotionStack
      position="relative"
      initial={false}
      animate={height ? {height} : undefined}
      transition={theme.motion.framer.spring.moderate}
    >
      <AnimatePresence initial={false} mode="wait" custom={direction}>
        <MotionStack
          key={step}
          ref={ref}
          gap="xl"
          initial={{opacity: 0, ...slideOffsets[direction].enter}}
          animate={{opacity: 1, x: 0, y: 0}}
          variants={slideVariants}
          exit="exit"
          transition={theme.motion.framer.smooth.moderate}
          onAnimationComplete={animation => {
            if (animation !== 'exit') {
              onEntered?.();
            }
          }}
        >
          {children}
        </MotionStack>
      </AnimatePresence>
    </MotionStack>
  );
}

const MotionStack = motion.create(Stack);
