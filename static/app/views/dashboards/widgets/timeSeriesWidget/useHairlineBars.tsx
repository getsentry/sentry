import {useCallback, useLayoutEffect, useState} from 'react';
import {useResizeObserver} from '@react-aria/utils';

/**
 * The narrowest space per bar, in pixels, that still fits a bar about 2px wide,
 * enough to show its low confidence stripes. Narrower bars draw them as
 * scattered dots
 */
const MIN_STRIPED_BAR_SPACING = 4;

/**
 * Whether `barCount` bars are packed so tightly across the element holding the
 * chart that they're too thin to stripe. Only changes when the width crosses
 * that line, so resizing doesn't redraw the chart on every pixel
 */
export function useHairlineBars(
  ref: React.RefObject<HTMLElement | null>,
  barCount: number
): boolean {
  const [hairline, setHairline] = useState(false);

  const measure = useCallback(() => {
    const width = ref.current?.clientWidth ?? 0;
    setHairline(
      width > 0 && barCount > 0 && width / barCount < MIN_STRIPED_BAR_SPACING
    );
  }, [barCount, ref]);

  useLayoutEffect(measure, [measure]);
  useResizeObserver({ref, onResize: measure});

  return hairline;
}
