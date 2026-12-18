import {Fragment, useRef} from 'react';
import {css, keyframes, type SerializedStyles} from '@emotion/react';
import styled from '@emotion/styled';

import nebulaTile from 'sentry-images/brandPageLayout/animated/nebula-tile.svg';
import starsTile from 'sentry-images/brandPageLayout/animated/stars-tile.svg';

import {
  entranceAnimation,
  ISLAND_PAN,
  STARS_PAN,
  useArtworkEntrance,
} from './artworkEntrance';
import {ARTWORK_HEIGHT, ARTWORK_PLAYBACK_RATE} from './artworkLayers';
import {
  BURST_CYCLE,
  BURSTS,
  PING_DOTS,
  SPARKLE_ORIGIN,
  SPARKLE_PATH,
  SPARKLES,
  STAR_TILE_HEIGHT,
  STAR_TILE_WIDTH,
  TWINKLE_STARS,
} from './backgroundStars';
import {useArtworkActivity} from './useArtworkActivity';

// The artwork and this background share a height, so container-height units
// keep artwork-unit distances in step with the illustration.
const toContainerHeight = (value: number) => `${(value / ARTWORK_HEIGHT) * 100}cqh`;

const PAN_LENGTH = toContainerHeight(ISLAND_PAN.from.x ?? 0);
// Covers the right edge while the nebula overshoots past its resting place.
const OVERSHOOT_ROOM = toContainerHeight(100);

const TILE_WIDTH = toContainerHeight(
  (ARTWORK_HEIGHT * STAR_TILE_WIDTH) / STAR_TILE_HEIGHT
);
// Covers the pan plus a content column up to 2.8 times as wide as it is tall.
const TILE_COPIES = 3;
// Covers the resting view and most of the view before the pan. Twinkling costs
// main-thread work on every frame, so it stays on as few copies as that allows.
const TWINKLE_TILES = 2;

function TileCopies({src}: {src: string}) {
  return Array.from({length: TILE_COPIES}, (_, copy) => (
    <Tile key={copy} src={src} alt="" style={{right: `calc(${copy} * ${TILE_WIDTH})`}} />
  ));
}

/**
 * Tiles the nebula and stars, and pans them in with the illustration. Dimmer
 * stars are part of a static tile; brighter ones twinkle.
 */
export function BrandPageBackground() {
  const surface = useRef<HTMLDivElement>(null);
  const {hasBeenVisible, isActive, reducedMotion} = useArtworkActivity(surface);
  const {state: entrance} = useArtworkEntrance();
  const isEntering = !reducedMotion && !entrance.isSettled;
  const panPlayState = entrance.isPlaying ? 'running' : 'paused';
  const twinklePlayState = isActive ? 'running' : 'paused';

  return (
    <Sky ref={surface} aria-hidden="true" data-test-id="brand-art-background">
      {hasBeenVisible && (
        <Fragment>
          <NebulaStrip
            data-test-id="brand-art-nebula"
            $entrance={isEntering ? NEBULA_ENTRANCE : undefined}
            style={{animationPlayState: panPlayState}}
          >
            <TileCopies src={nebulaTile} />
          </NebulaStrip>
          <Strip
            data-test-id="brand-art-stars"
            $entrance={isEntering ? STARS_ENTRANCE : undefined}
            style={{animationPlayState: panPlayState}}
          >
            <TileCopies src={starsTile} />
            <Twinkles
              viewBox={`0 0 ${STAR_TILE_WIDTH * TWINKLE_TILES} ${STAR_TILE_HEIGHT}`}
              fill="white"
            >
              {Array.from({length: TWINKLE_TILES}, (_, tile) => (
                <g key={tile} transform={`translate(${tile * STAR_TILE_WIDTH} 0)`}>
                  {TWINKLE_STARS.map((star, index) => (
                    <circle
                      key={`${star.x}-${star.y}`}
                      cx={star.x}
                      cy={star.y}
                      r={star.radius}
                      fillOpacity={star.opacity}
                      data-twinkle="true"
                      style={{
                        animationDelay: `${(-index * 0.37) / ARTWORK_PLAYBACK_RATE}s`,
                        animationDuration: `${(4 + (index % 7) * 0.4) / ARTWORK_PLAYBACK_RATE}s`,
                        animationPlayState: twinklePlayState,
                      }}
                    />
                  ))}
                  {SPARKLES.map((sparkle, index) => (
                    <g
                      key={`${sparkle.x}-${sparkle.y}`}
                      transform={`translate(${sparkle.x} ${sparkle.y}) scale(${sparkle.scale}) translate(${-SPARKLE_ORIGIN.x} ${-SPARKLE_ORIGIN.y})`}
                    >
                      <path
                        d={SPARKLE_PATH}
                        data-sparkle="true"
                        style={{
                          // The comp breathes its crosses in two alternating groups.
                          animationDelay: index % 2 ? '-0.8s' : '0s',
                          animationPlayState: twinklePlayState,
                        }}
                      />
                    </g>
                  ))}
                  {PING_DOTS.map((dot, index) => (
                    <circle
                      key={`${dot.x}-${dot.y}`}
                      cx={dot.x}
                      cy={dot.y}
                      r={dot.radius}
                      data-ping={index}
                      style={{animationPlayState: twinklePlayState}}
                    />
                  ))}
                  {BURSTS.map((burst, index) => (
                    <g
                      key={index}
                      transform={`translate(${burst.x} ${burst.y})`}
                      style={{
                        animationDelay: `${burst.at - BURST_CYCLE}s`,
                        animationPlayState: twinklePlayState,
                      }}
                    >
                      <path
                        d={BURST_CROSS}
                        stroke="white"
                        strokeWidth={1.9}
                        strokeLinecap="round"
                        data-burst-cross="true"
                      />
                      <circle r={9.57} data-burst-dot="true" />
                    </g>
                  ))}
                </g>
              ))}
            </Twinkles>
          </Strip>
        </Fragment>
      )}
    </Sky>
  );
}

const NEBULA_ENTRANCE = entranceAnimation(ISLAND_PAN, toContainerHeight);
const STARS_ENTRANCE = entranceAnimation(STARS_PAN, toContainerHeight);

// Container-height units below resolve against this element.
const Sky = styled('div')`
  position: absolute;
  inset: 0;
  overflow: hidden;
  container-type: size;
  background: #311a54;
  pointer-events: none;
`;

const Strip = styled('div')<{$entrance?: SerializedStyles}>`
  position: absolute;
  top: 0;
  bottom: 0;
  left: calc(-1 * ${PAN_LENGTH});
  right: calc(-1 * ${OVERSHOOT_ROOM});
  ${p => p.$entrance}

  @media (prefers-reduced-motion: reduce) {
    animation: none;
  }
`;

// The nebula grain is an SVG filter that is slow to rasterize. Its own layer
// keeps it from being rasterized again when the pan ends or a star twinkles.
const NebulaStrip = styled(Strip)`
  will-change: transform;
`;

// Images rather than a repeating background: Chrome rasterizes the filtered
// SVG several times slower as a repeating background.
const Tile = styled('img')`
  position: absolute;
  top: 0;
  height: 100%;
  width: auto;
  max-width: none;
`;

// One burst from the star comp: the cross stretches out over 0.2s while a dot
// flashes, then both shrink away by 0.5s.
const BURST_CROSS = 'M0 -27.75V27.75M-21.05 0H21.05';
const burstEnd = (0.5 / BURST_CYCLE) * 100;

const burstCross = keyframes`
  0% { opacity: 1; transform: scale(0.04); }
  ${(0.2 / BURST_CYCLE) * 100}% { transform: scale(1); }
  ${burstEnd}% { opacity: 1; transform: scale(0.04); }
  ${burstEnd + 0.01}%, 100% { opacity: 0; transform: scale(0.04); }
`;

const burstDot = keyframes`
  0% { opacity: 1; transform: scale(0.0125); }
  ${(0.1 / BURST_CYCLE) * 100}% { transform: scale(1); }
  ${burstEnd}% { opacity: 1; transform: scale(0.1); }
  ${burstEnd + 0.01}%, 100% { opacity: 0; transform: scale(0.1); }
`;

const PING_ANIMATIONS = PING_DOTS.map(
  dot => keyframes`
    0%, 100% { transform: scale(1); }
    ${dot.pings
      .map(at => {
        const percent = (seconds: number) => (seconds / dot.cycle) * 100;
        return `${percent(at)}% { transform: scale(1); }
          ${percent(at + 0.1)}% { transform: scale(${dot.peak}); }
          ${percent(at + 0.3)}% { transform: scale(1); }`;
      })
      .join('\n')}
  `
);

const breathe = keyframes`
  0%, 100% { transform: scale(1, 1); }
  60% { transform: scale(1.32, 1.92); }
`;

const twinkle = keyframes`
  0%, 100% { opacity: 0.35; transform: scale(0.85); }
  50% { opacity: 1; transform: scale(1.1); }
`;

const Twinkles = styled('svg')`
  position: absolute;
  top: 0;
  right: 0;
  height: 100%;
  aspect-ratio: ${(STAR_TILE_WIDTH * TWINKLE_TILES) / STAR_TILE_HEIGHT};

  [data-twinkle],
  [data-sparkle],
  [data-ping],
  [data-burst-cross],
  [data-burst-dot] {
    transform-box: fill-box;
    transform-origin: center;
  }

  [data-twinkle] {
    animation: ${twinkle} ${5 / ARTWORK_PLAYBACK_RATE}s ease-in-out infinite;
  }

  [data-sparkle] {
    animation: ${breathe} 2s ease-in-out infinite;
  }

  ${PING_DOTS.map(
    (dot, index) => css`
      [data-ping='${index}'] {
        animation: ${PING_ANIMATIONS[index]} ${dot.cycle}s linear infinite;
      }
    `
  )}

  /* Bursts stay hidden unless their animation shows them. */
  [data-burst-cross],
  [data-burst-dot] {
    opacity: 0;
    animation-duration: ${BURST_CYCLE}s;
    animation-timing-function: linear;
    animation-iteration-count: infinite;
    animation-delay: inherit;
    animation-play-state: inherit;
  }

  [data-burst-cross] {
    animation-name: ${burstCross};
  }

  [data-burst-dot] {
    animation-name: ${burstDot};
  }

  @media (prefers-reduced-motion: reduce) {
    [data-twinkle],
    [data-sparkle],
    [data-ping],
    [data-burst-cross],
    [data-burst-dot] {
      animation: none;
    }
  }
`;
