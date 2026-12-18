import {useRef, useState} from 'react';
import styled from '@emotion/styled';

import critterImage from 'sentry-images/brandPageLayout/animated/critter.avif';

import {Container} from '@sentry/scraps/layout';

import {
  EASY_EASE,
  entranceAnimation,
  useArtworkEntrance,
} from 'sentry/components/brandPageLayout/artworkEntrance';
import {ARTWORK_PLAYBACK_RATE} from 'sentry/components/brandPageLayout/artworkLayers';
import {ArtworkSprite} from 'sentry/components/brandPageLayout/artworkSprite';
import {useArtworkActivity} from 'sentry/components/brandPageLayout/useArtworkActivity';

// Rises from below just before the artwork pans in, faded in case its starting
// point is still on screen.
const RISE = entranceAnimation(
  {
    from: {y: 177.8},
    startFrame: 8,
    landFrame: 12,
    landEase: EASY_EASE,
    fadeInFrame: 11,
    overshoot: {y: -17.6, settleFrame: 14, ease: EASY_EASE},
  },
  value => `${value}%`
);

export function AuthCritter() {
  const surface = useRef<HTMLDivElement>(null);
  const {hasBeenVisible, isActive, reducedMotion} = useArtworkActivity(surface);
  const {state: entrance} = useArtworkEntrance();
  // Pages reached after the artwork lands keep the critter in place.
  const [shouldRise] = useState(!entrance.isSettled);
  const [hasRisen, setHasRisen] = useState(false);
  const playState = isActive ? 'running' : 'paused';

  return (
    <Container
      ref={surface}
      position="absolute"
      top="calc(100% + 32px)"
      right="0"
      pointerEvents="none"
      width="clamp(140px, 18vw, 200px)"
      style={{aspectRatio: '400 / 503'}}
      aria-hidden="true"
    >
      <Rise
        height="100%"
        $isRising={shouldRise && !hasRisen && !reducedMotion}
        style={{animationPlayState: playState}}
        onAnimationEnd={event => {
          if (event.target === event.currentTarget) {
            setHasRisen(true);
          }
        }}
      >
        <ArtworkSprite
          src={hasBeenVisible ? critterImage : undefined}
          alt=""
          draggable={false}
          decoding="async"
          data-test-id="auth-critter"
          $lastFrame={`${(4 / 3) * 100}%`}
          style={{
            animationDuration: `${4 / (10 * ARTWORK_PLAYBACK_RATE)}s`,
            animationTimingFunction: 'steps(4, end)',
            animationPlayState: playState,
          }}
        />
      </Rise>
    </Container>
  );
}

const Rise = styled(Container)<{$isRising: boolean}>`
  ${p => p.$isRising && RISE}

  @media (prefers-reduced-motion: reduce) {
    animation: none;
  }
`;
