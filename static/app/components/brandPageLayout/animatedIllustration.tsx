import {Fragment, useCallback, useEffect, useRef, useState} from 'react';
import {css, keyframes, type SerializedStyles} from '@emotion/react';
import styled from '@emotion/styled';

import {Container} from '@sentry/scraps/layout';

import {paperCutMask} from './art';
import {
  appearAnimation,
  entranceAnimation,
  framesToSeconds,
  ISLAND_PAN,
  useArtworkEntrance,
} from './artworkEntrance';
import {
  ARTWORK_BLEED,
  ARTWORK_HEIGHT,
  ARTWORK_LAYERS,
  ARTWORK_PLAYBACK_RATE,
  ARTWORK_WIDTH,
} from './artworkLayers';
import {ArtworkSprite} from './artworkSprite';
import {useArtworkActivity} from './useArtworkActivity';

type Layer = (typeof ARTWORK_LAYERS)[number];

function layerEntrance(layer: Layer) {
  if (layer.entrance) {
    return entranceAnimation(layer.entrance, (value, axis) =>
      axis === 'x'
        ? `${(value / layer.width) * 100}%`
        : `${(value / layer.height) * 100}%`
    );
  }
  return layer.appearFrame === undefined ? undefined : appearAnimation(layer.appearFrame);
}

const LAYER_ENTRANCES = new Map(
  ARTWORK_LAYERS.flatMap(layer => {
    const entrance = layerEntrance(layer);
    return entrance ? [[layer.id, entrance] as const] : [];
  })
);

const LAYERS_BY_ID = new Map(ARTWORK_LAYERS.map(layer => [layer.id, layer]));

const ISLAND_ENTRANCE = entranceAnimation(ISLAND_PAN, (value, axis) =>
  axis === 'x'
    ? `${(value / ARTWORK_WIDTH) * 100}%`
    : `${(value / ARTWORK_HEIGHT) * 100}%`
);

/**
 * Pans the illustration in from under the content column, then lets each
 * character react to the pointer.
 */
export function AnimatedIllustration() {
  const surface = useRef<HTMLDivElement>(null);
  const {hasBeenVisible, isActive, reducedMotion} = useArtworkActivity(surface);
  const {state: entrance, setState: setEntrance} = useArtworkEntrance();
  const [loadedAssets, setLoadedAssets] = useState<ReadonlySet<string>>(new Set());
  const [hoveredLayers, setHoveredLayers] = useState<ReadonlySet<string>>(new Set());
  const [finishedEntrances, setFinishedEntrances] = useState<ReadonlySet<string>>(
    new Set()
  );
  const isReady = loadedAssets.size === ARTWORK_LAYERS.length;
  const shouldPlay = isReady && isActive;
  const isIslandEntering = !reducedMotion && !entrance.isSettled;
  const entrancePlayState = entrance.isPlaying ? 'running' : 'paused';

  // The background reads the same flag, so both start in one commit.
  useEffect(() => {
    setEntrance(previous =>
      previous.isPlaying === shouldPlay ? previous : {...previous, isPlaying: shouldPlay}
    );
  }, [setEntrance, shouldPlay]);

  const onAssetLoad = useCallback((id: string) => {
    setLoadedAssets(previous =>
      previous.has(id) ? previous : new Set(previous).add(id)
    );
  }, []);

  const onEntranceEnd = useCallback((id: string) => {
    setFinishedEntrances(previous =>
      previous.has(id) ? previous : new Set(previous).add(id)
    );
  }, []);

  const hasEntered = (layer: Layer) =>
    LAYER_ENTRANCES.has(layer.id)
      ? reducedMotion || finishedEntrances.has(layer.id)
      : layer.plane !== 'island' || entrance.isSettled;

  const renderLayer = (layer: Layer) => {
    // Split sprites follow their leader, so both halves swap frames in step.
    const leader = LAYERS_BY_ID.get(layer.playsWith ?? layer.id) ?? layer;
    return (
      <IllustrationLayer
        key={layer.id}
        layer={layer}
        hasEntered={hasEntered(layer)}
        isEntering={
          LAYER_ENTRANCES.has(layer.id) &&
          !reducedMotion &&
          !finishedEntrances.has(layer.id)
        }
        isLeaderReady={hasEntered(leader)}
        isActive={isActive}
        isHovered={hoveredLayers.has(leader.id)}
        entrancePlayState={entrancePlayState}
        reducedMotion={reducedMotion}
        onAssetLoad={onAssetLoad}
        onEntranceEnd={onEntranceEnd}
      />
    );
  };

  return (
    <Container
      ref={surface}
      position="relative"
      height="100%"
      aria-hidden="true"
      data-test-id="animated-illustration"
      onPointerMove={event => {
        if (event.pointerType === 'touch' || !isActive) {
          return;
        }

        const hovered = new Set(
          Array.from(
            event.currentTarget.querySelectorAll<HTMLImageElement>('[data-artwork-hit]')
          ).flatMap(image => {
            const bounds = image.getBoundingClientRect();
            const id = image.dataset.artworkHit;
            return id &&
              event.clientX >= bounds.left &&
              event.clientX <= bounds.right &&
              event.clientY >= bounds.top &&
              event.clientY <= bounds.bottom
              ? [id]
              : [];
          })
        );

        setHoveredLayers(previous =>
          previous.size === hovered.size && [...hovered].every(id => previous.has(id))
            ? previous
            : hovered
        );
      }}
      onPointerLeave={() => setHoveredLayers(new Set())}
    >
      {hasBeenVisible && (
        <Fragment>
          <PaperCut position="absolute" inset="0">
            {ARTWORK_LAYERS.filter(layer => layer.plane === 'back').map(renderLayer)}
            <IslandClip
              position="absolute"
              inset="0"
              $isEntering={isIslandEntering}
              style={{animationPlayState: entrancePlayState}}
            >
              <IslandPan
                data-test-id="artwork-island"
                position="absolute"
                inset="0"
                $isEntering={isIslandEntering}
                style={{animationPlayState: entrancePlayState}}
                onAnimationEnd={event => {
                  if (event.target === event.currentTarget) {
                    setEntrance(previous => ({...previous, isSettled: true}));
                  }
                }}
              >
                {ARTWORK_LAYERS.filter(layer => layer.plane === 'island').map(
                  renderLayer
                )}
              </IslandPan>
            </IslandClip>
          </PaperCut>
          {/* Outside the mask, so the bird can fly in over the content column. */}
          {ARTWORK_LAYERS.filter(layer => layer.plane === 'front').map(renderLayer)}
        </Fragment>
      )}
    </Container>
  );
}

interface IllustrationLayerProps {
  entrancePlayState: 'running' | 'paused';
  hasEntered: boolean;
  isActive: boolean;
  isEntering: boolean;
  isHovered: boolean;
  /** The layer whose playback this one follows has entered. */
  isLeaderReady: boolean;
  layer: Layer;
  onAssetLoad: (id: string) => void;
  onEntranceEnd: (id: string) => void;
  reducedMotion: boolean;
}

function IllustrationLayer({
  entrancePlayState,
  hasEntered,
  isActive,
  isEntering,
  isHovered,
  isLeaderReady,
  layer,
  onAssetLoad,
  onEntranceEnd,
  reducedMotion,
}: IllustrationLayerProps) {
  const [hasFailed, setHasFailed] = useState(false);
  const image = useRef<HTMLImageElement>(null);
  const canPlay = isLeaderReady && !hasFailed && isActive;
  const isPlaying = canPlay && (layer.playback === 'idle' || isHovered);
  const animationPlayState = isPlaying ? 'running' : 'paused';

  useEffect(() => {
    // Activity can preload images before their load handlers become active.
    if (image.current?.complete && image.current.naturalWidth > 0) {
      onAssetLoad(layer.id);
    }
  }, [layer.id, onAssetLoad]);

  return (
    <EntranceLayer
      data-artwork-layer={layer.id}
      position="absolute"
      left={`${(layer.x / ARTWORK_WIDTH) * 100}%`}
      top={`${(layer.y / ARTWORK_HEIGHT) * 100}%`}
      width={`${(layer.width / ARTWORK_WIDTH) * 100}%`}
      height={`${(layer.height / ARTWORK_HEIGHT) * 100}%`}
      $entrance={isEntering ? LAYER_ENTRANCES.get(layer.id) : undefined}
      onAnimationEnd={event => {
        if (event.target === event.currentTarget) {
          onEntranceEnd(layer.id);
        }
      }}
      style={{
        animationPlayState: entrancePlayState,
        opacity: hasFailed ? 0 : undefined,
        pointerEvents: layer.frames > 1 && !reducedMotion ? 'auto' : 'none',
      }}
    >
      <Drift
        position="absolute"
        inset="0"
        $x={`${((layer.drift?.x ?? 0) / layer.width) * 100}%`}
        $y={`${((layer.drift?.y ?? 0) / layer.height) * 100}%`}
        style={{
          animationName: layer.drift && !reducedMotion ? undefined : 'none',
          animationPlayState: canPlay && layer.drift ? 'running' : 'paused',
        }}
      >
        <ArtworkSprite
          ref={image}
          src={layer.src}
          data-artwork-hit={
            layer.frames > 1 && hasEntered ? (layer.playsWith ?? layer.id) : undefined
          }
          alt=""
          draggable={false}
          decoding="async"
          onLoad={() => onAssetLoad(layer.id)}
          onError={() => {
            setHasFailed(true);
            onAssetLoad(layer.id);
          }}
          style={{
            animationName:
              layer.frames > 1 && layer.playback !== 'reaction' && !reducedMotion
                ? undefined
                : 'none',
            animationDuration: `${layer.frames / ((layer.fps ?? 4) * ARTWORK_PLAYBACK_RATE)}s`,
            animationTimingFunction: `steps(${layer.frames}, end)`,
            animationPlayState,
            objectPosition:
              layer.playback === 'reaction' && isHovered && isActive
                ? '100% 0%'
                : '0% 0%',
          }}
          $lastFrame={
            layer.frames > 1 ? `${(layer.frames / (layer.frames - 1)) * 100}%` : '0%'
          }
        />
      </Drift>
    </EntranceLayer>
  );
}

const PaperCut = styled(Container)`
  ${paperCutMask}
`;

const reducedMotionNone = css`
  @media (prefers-reduced-motion: reduce) {
    animation: none;
  }
`;

const EntranceLayer = styled(Container)<{$entrance?: SerializedStyles}>`
  ${p => p.$entrance}
  ${reducedMotionNone}
`;

// Keeps the island under the content column, past the artwork's right bleed,
// until it lands.
const tuckUnderContent = keyframes`
  from, to {
    clip-path: inset(-100% ${(ARTWORK_BLEED / ARTWORK_WIDTH) * 100}% -100% -100%);
  }
`;

const IslandClip = styled(Container)<{$isEntering: boolean}>`
  ${p =>
    p.$isEntering &&
    css`
      animation: ${tuckUnderContent} ${framesToSeconds(ISLAND_PAN.landFrame)} linear 1
        backwards;
    `}
  ${reducedMotionNone}
`;

const IslandPan = styled(Container)<{$isEntering: boolean}>`
  ${p => p.$isEntering && ISLAND_ENTRANCE}
  ${reducedMotionNone}
`;

const float = keyframes`
  from { transform: translate(0, 0); }
  to { transform: translate(var(--drift-x), var(--drift-y)); }
`;

// Floats start from their far end, so a layer that flies in lands there and
// drifts on the way it came before turning back.
const Drift = styled(Container)<{$x: string; $y: string}>`
  --drift-x: ${p => p.$x};
  --drift-y: ${p => p.$y};
  animation: ${float} ${3 / ARTWORK_PLAYBACK_RATE}s ease-in-out infinite alternate-reverse;

  @media (prefers-reduced-motion: reduce) {
    animation: none;
  }
`;
