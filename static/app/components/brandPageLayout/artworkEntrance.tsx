import {
  createContext,
  useContext,
  useMemo,
  useState,
  type Dispatch,
  type SetStateAction,
} from 'react';
import {css, keyframes} from '@emotion/react';

/** Frame rate of the illustrator's After Effects composition that entrance frames refer to. */
const COMPOSITION_FPS = 24;

type CubicBezier = readonly [number, number, number, number];

interface Offset {
  x?: number;
  y?: number;
}

/**
 * One entrance move, transcribed from the illustrator's composition. Offsets
 * are relative to the resting place, and frames count from the moment the
 * artwork starts playing.
 */
export interface ArtworkEntrance {
  /** Offset the move starts from. */
  from: Offset;
  /** Easing from `from` to the landing offset. */
  landEase: CubicBezier;
  landFrame: number;
  startFrame: number;
  /** Frame when a layer that fades in becomes fully opaque. */
  fadeInFrame?: number;
  /** Offset past the resting place reached at `landFrame`, before settling. */
  overshoot?: Offset & {ease: CubicBezier; settleFrame: number};
}

// After Effects' default ease: zero speed with one-third influence on both sides.
export const EASY_EASE = [1 / 3, 0, 2 / 3, 1] as const;

/** Distance, in artwork units, that the scene pans before the island lands. */
const PAN_DISTANCE = 2222.22;

/** The island, its clouds, and the nebula pan in together and overshoot slightly. */
export const ISLAND_PAN: ArtworkEntrance = {
  from: {x: PAN_DISTANCE},
  startFrame: 10,
  landFrame: 20,
  landEase: EASY_EASE,
  overshoot: {x: -54, settleFrame: 24, ease: [1 / 3, 0, 5 / 6, 1]},
};

/** Stars cover the same distance, but stop without overshooting. */
export const STARS_PAN: ArtworkEntrance = {
  from: {x: PAN_DISTANCE},
  startFrame: 10,
  landFrame: 20,
  landEase: [0.192, 0, 0.808, 1],
};

type ToLength = (value: number, axis: 'x' | 'y') => string;

function translate(offset: Offset, toLength: ToLength) {
  return `translate(${toLength(offset.x ?? 0, 'x')}, ${toLength(offset.y ?? 0, 'y')})`;
}

function bezier(ease: CubicBezier) {
  return `cubic-bezier(${ease.join(', ')})`;
}

export function framesToSeconds(frames: number) {
  return `${frames / COMPOSITION_FPS}s`;
}

/**
 * Builds the CSS animation for an entrance. Animations fill backwards only, so
 * the starting pose holds while paused and the resting styles apply once the
 * entrance ends.
 */
export function entranceAnimation(entrance: ArtworkEntrance, toLength: ToLength) {
  const {from, landEase, landFrame, startFrame, fadeInFrame, overshoot} = entrance;
  const endFrame = overshoot?.settleFrame ?? landFrame;
  const landing = overshoot
    ? `${((landFrame - startFrame) / (endFrame - startFrame)) * 100}% {
        transform: ${translate(overshoot, toLength)};
        animation-timing-function: ${bezier(overshoot.ease)};
      }`
    : '';

  const move = keyframes`
    from {
      transform: ${translate(from, toLength)};
      animation-timing-function: ${bezier(landEase)};
    }
    ${landing}
    to {
      transform: translate(0, 0);
    }
  `;

  const timing = `${framesToSeconds(endFrame - startFrame)} linear ${framesToSeconds(startFrame)} 1 backwards`;

  if (fadeInFrame === undefined) {
    return css`
      animation: ${move} ${timing};
    `;
  }

  // The fade shares the move's duration so both end together: the first
  // animationend marks the whole entrance finished.
  const fadeIn = keyframes`
    from {
      opacity: 0;
    }
    ${((fadeInFrame - startFrame) / (endFrame - startFrame)) * 100}% {
      opacity: 1;
    }
  `;

  return css`
    animation:
      ${move} ${timing},
      ${fadeIn} ${timing};
  `;
}

/**
 * Keeps a layer hidden until `frame`, then turns it on at once, the way the
 * composition pops its effects on once everything has landed.
 */
export function appearAnimation(frame: number) {
  const hidden = keyframes`
    from, to {
      opacity: 0;
    }
  `;

  return css`
    animation: ${hidden} ${framesToSeconds(frame)} linear 1;
  `;
}

interface ArtworkEntranceState {
  /** The entrance is running, rather than holding its first frame. */
  isPlaying: boolean;
  /** The island has landed. Late arrivals skip their entrance. */
  isSettled: boolean;
}

interface ArtworkEntranceValue {
  setState: Dispatch<SetStateAction<ArtworkEntranceState>>;
  state: ArtworkEntranceState;
}

const INITIAL_STATE: ArtworkEntranceState = {isPlaying: false, isSettled: false};

const ArtworkEntranceContext = createContext<ArtworkEntranceValue | null>(null);

/**
 * Lets the artwork drive the background, so both start in the same frame.
 */
export function ArtworkEntranceProvider({children}: {children: React.ReactNode}) {
  const [state, setState] = useState(INITIAL_STATE);
  const value = useMemo(() => ({state, setState}), [state]);

  return <ArtworkEntranceContext value={value}>{children}</ArtworkEntranceContext>;
}

/** Falls back to local state when the artwork renders outside a provider. */
export function useArtworkEntrance(): ArtworkEntranceValue {
  const shared = useContext(ArtworkEntranceContext);
  const [state, setState] = useState(INITIAL_STATE);
  return shared ?? {state, setState};
}
