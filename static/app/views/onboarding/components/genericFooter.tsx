import {motion} from 'motion/react';

import {
  Container,
  type ContainerProps,
  Grid,
  type GridProps,
} from '@sentry/scraps/layout';

import {ONBOARDING_STAGGER} from 'sentry/views/onboarding/animations';

export const FOOTER_HEIGHT = '72px';

const footerChromeProps = {
  position: 'fixed',
  bottom: 0,
  left: 0,
  height: FOOTER_HEIGHT,
  background: 'primary',
  borderTopColor: 'secondary',
  edgeGutter: '0',
  style: {
    zIndex: 100,
    boxSizing: 'content-box',
    width: 'auto',
    right: 0,
    paddingBottom: 'var(--safe-area-bottom, 0px)',
  },
} as const satisfies ContainerProps;

// Motion defaults its second type argument to 'div', which drops the grid props.
const MotionGrid = motion.create<GridProps, string>(Grid);

export function GridFooter(props: React.ComponentProps<typeof MotionGrid>) {
  return (
    <Container {...footerChromeProps} containerType="inline-size">
      <MotionGrid
        height="100%"
        align="center"
        gap="md"
        // Equal tracks center the status under the page content, but on narrow
        // screens they squeeze the buttons, so sizing the side tracks to their
        // content leaves the middle track whatever width is left.
        columns={{zero: 'auto 1fr auto', xl: 'repeat(3, 1fr)'}}
        padding={{zero: '0 md', md: '0 3xl'}}
        {...ONBOARDING_STAGGER}
        {...props}
      />
    </Container>
  );
}
