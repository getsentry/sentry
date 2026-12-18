import birdImage from 'sentry-images/brandPageLayout/animated/bird.avif';
import catImage from 'sentry-images/brandPageLayout/animated/cat.avif';
import charactersImage from 'sentry-images/brandPageLayout/animated/characters.avif';
import cloudsImage from 'sentry-images/brandPageLayout/animated/clouds.avif';
import detailsImage from 'sentry-images/brandPageLayout/animated/details.avif';
import errorImage from 'sentry-images/brandPageLayout/animated/error.avif';
import littleBugImage from 'sentry-images/brandPageLayout/animated/little-bug.avif';
import platform01Image from 'sentry-images/brandPageLayout/animated/platform-01.avif';
import platform02Image from 'sentry-images/brandPageLayout/animated/platform-02.avif';
import runningErrorImage from 'sentry-images/brandPageLayout/animated/running-error.avif';
import seerImage from 'sentry-images/brandPageLayout/animated/seer.avif';
import sentryImage from 'sentry-images/brandPageLayout/animated/sentry.avif';
import spwdBackgroundImage from 'sentry-images/brandPageLayout/animated/spwd-background.avif';
import spwdImage from 'sentry-images/brandPageLayout/animated/spwd.avif';
import thumbsUpImage from 'sentry-images/brandPageLayout/animated/thumbs-up.avif';
import trashFireImage from 'sentry-images/brandPageLayout/animated/trash-fire.avif';
import ufoCrashImage from 'sentry-images/brandPageLayout/animated/ufo-crash.avif';
import ufoBlastImage from 'sentry-images/brandPageLayout/animated/ufo-blast.avif';
import ufoImage from 'sentry-images/brandPageLayout/animated/ufo.avif';
import wizardBlastImage from 'sentry-images/brandPageLayout/animated/wizard-blast.avif';
import wizardImage from 'sentry-images/brandPageLayout/animated/wizard.avif';

import {EASY_EASE, type ArtworkEntrance} from './artworkEntrance';

export const ARTWORK_WIDTH = 2800;
export const ARTWORK_HEIGHT = 2000;
export const ARTWORK_BLEED = 200;
export const ARTWORK_PLAYBACK_RATE = 2;

interface ArtworkPlacement {
  height: number;
  id: string;
  /**
   * Island layers pan in together. Back and front layers stay outside the
   * island's clip and arrive on their own.
   */
  plane: 'back' | 'island' | 'front';
  src: string;
  width: number;
  x: number;
  y: number;
  /** Frame when the layer turns on, after everything else has landed. */
  appearFrame?: number;
  drift?: {x?: number; y?: number};
  /** A move of its own, after or on top of the island pan. */
  entrance?: ArtworkEntrance;
  fps?: number;
  /**
   * Another layer whose hover and playback this one shares, so the two halves
   * of a split sprite swap frames together.
   */
  playsWith?: string;
}

type ArtworkLayer = ArtworkPlacement &
  (
    | {frames: 1; playback: 'static'}
    | {frames: 2 | 8; playback: 'hover' | 'idle'}
    | {frames: 2; playback: 'reaction'}
  );

/** Coordinates and stacking order follow the illustrator’s delivery composition. */
export const ARTWORK_LAYERS: readonly ArtworkLayer[] = [
  {
    id: 'ufo-crash',
    plane: 'back',
    src: ufoCrashImage,
    x: 159.69,
    y: 816.62,
    width: 628.58,
    height: 838.46,
    frames: 1,
    playback: 'static',
    entrance: {
      from: {y: 1428.8},
      startFrame: 12,
      landFrame: 16,
      landEase: EASY_EASE,
      overshoot: {y: -31.82, settleFrame: 18, ease: EASY_EASE},
    },
  },
  {
    id: 'clouds',
    plane: 'island',
    src: cloudsImage,
    x: 377.78,
    y: 42.82,
    width: 1364.22,
    height: 561.27,
    frames: 1,
    playback: 'static',
  },
  {
    id: 'platform-01',
    plane: 'island',
    src: platform01Image,
    x: 1595.28,
    y: 47.02,
    width: 1028.28,
    height: 1860.28,
    frames: 1,
    playback: 'static',
  },
  {
    id: 'platform-02',
    plane: 'island',
    src: platform02Image,
    x: 1026.32,
    y: 310.07,
    width: 1323.22,
    height: 1801.49,
    frames: 1,
    playback: 'static',
  },
  {
    id: 'characters',
    plane: 'island',
    src: charactersImage,
    x: 1051.15,
    y: 54.48,
    width: 1475.52,
    height: 1945.1,
    frames: 1,
    playback: 'static',
  },
  {
    id: 'details',
    plane: 'island',
    src: detailsImage,
    x: 1090.37,
    y: 51.83,
    width: 1340.37,
    height: 1885.21,
    frames: 1,
    playback: 'static',
  },
  {
    id: 'spwd-background',
    plane: 'island',
    src: spwdBackgroundImage,
    x: 1180.39,
    y: 51.83,
    width: 125.03,
    height: 142.02,
    frames: 1,
    playback: 'static',
    entrance: {from: {y: -264.1}, startFrame: 25, landFrame: 30, landEase: EASY_EASE},
  },
  {
    id: 'spwd',
    plane: 'island',
    src: spwdImage,
    x: 1223.41,
    y: 104.84,
    width: 285.08,
    height: 259.03,
    frames: 1,
    playback: 'static',
    entrance: {
      from: {y: -442.3},
      startFrame: 18,
      landFrame: 26,
      landEase: EASY_EASE,
      overshoot: {y: 30.23, settleFrame: 29, ease: EASY_EASE},
    },
  },
  {
    id: 'error',
    plane: 'island',
    src: errorImage,
    x: 2431.54,
    y: 584.79,
    width: 146.81,
    height: 212.53,
    frames: 1,
    playback: 'static',
  },
  {
    id: 'cat',
    plane: 'island',
    src: catImage,
    x: 1268.98,
    y: 635.1,
    width: 179.4,
    height: 505.09,
    frames: 2,
    playback: 'reaction',
  },
  {
    id: 'running-error',
    plane: 'island',
    src: runningErrorImage,
    x: 1341.62,
    y: 331.45,
    width: 181,
    height: 165,
    frames: 8,
    playback: 'hover',
    fps: 10,
  },
  {
    id: 'wizard',
    plane: 'island',
    src: wizardImage,
    x: 1569.99,
    y: 131.8,
    width: 316.97,
    height: 302.69,
    frames: 2,
    playback: 'hover',
  },
  {
    id: 'wizard-blast',
    plane: 'island',
    src: wizardBlastImage,
    x: 1393,
    y: 104.83,
    width: 320.97,
    height: 329.66,
    frames: 2,
    playback: 'hover',
    playsWith: 'wizard',
    appearFrame: 33,
  },
  {
    id: 'ufo',
    plane: 'island',
    src: ufoImage,
    x: 2361.31,
    y: 112.78,
    width: 231.08,
    height: 171,
    frames: 2,
    playback: 'hover',
    entrance: {
      from: {y: -332.52},
      startFrame: 20,
      landFrame: 26,
      landEase: [0.0791, 0, 0.2366, 1],
      overshoot: {y: 50.9, settleFrame: 31, ease: [0.611, 0, 0.8706, 1]},
    },
  },
  {
    id: 'ufo-blast',
    plane: 'island',
    src: ufoBlastImage,
    x: 2368.31,
    y: 198.78,
    width: 206.07,
    height: 285,
    frames: 2,
    playback: 'hover',
    playsWith: 'ufo',
    appearFrame: 38,
  },
  {
    id: 'seer',
    plane: 'island',
    src: seerImage,
    x: 1801.63,
    y: 529.89,
    width: 126.67,
    height: 183.38,
    frames: 2,
    playback: 'hover',
  },
  {
    id: 'little-bug',
    plane: 'island',
    src: littleBugImage,
    x: 1362.26,
    y: 1330.72,
    width: 218.89,
    height: 195.04,
    frames: 2,
    playback: 'hover',
  },
  {
    id: 'thumbs-up',
    plane: 'island',
    src: thumbsUpImage,
    x: 2042.78,
    y: 1427.18,
    width: 136.21,
    height: 291.5,
    frames: 2,
    playback: 'hover',
  },
  {
    id: 'trash-fire',
    plane: 'island',
    src: trashFireImage,
    x: 958,
    y: 994.7,
    width: 235.85,
    height: 294.68,
    frames: 2,
    playback: 'idle',
    drift: {x: -32},
  },
  {
    id: 'sentry',
    plane: 'island',
    src: sentryImage,
    x: 2086.77,
    y: 652.32,
    width: 362.52,
    height: 409.69,
    frames: 2,
    playback: 'idle',
    drift: {y: -21},
  },
  {
    id: 'bird',
    plane: 'front',
    src: birdImage,
    x: 2213.97,
    y: 1017.49,
    width: 510.92,
    height: 347.68,
    frames: 2,
    playback: 'idle',
    // Bobs straight down first, so it never backs up along its flight path.
    drift: {y: 24},
    entrance: {
      from: {x: 569.61, y: -432.78},
      startFrame: 17,
      landFrame: 27,
      landEase: EASY_EASE,
      fadeInFrame: 23,
    },
  },
];
