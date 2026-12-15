import {useLayoutEffect} from 'react';
import {
  defaultRangeExtractor,
  useVirtualizer,
  type Range,
  type Rect,
  type VirtualizerOptions,
} from '@tanstack/react-virtual';

export interface UseVirtualRowsOptions {
  count: number;
  estimateSize: (index: number) => number;
  getScrollElement: () => HTMLElement | null;
  enabled?: boolean;
  estimateKey?: unknown;
  gap?: number;
  getItemKey?: (index: number) => string | number | bigint;
  initialRect?: Rect;
  observeElementRect?: VirtualizerOptions<HTMLElement, Element>['observeElementRect'];
  overscan?: number;
  /** Increase overscan to this many rows in the direction of travel. */
  overscanAhead?: number;
  paddingEnd?: number;
  paddingStart?: number;
  rangeExtractor?: (range: Range) => number[];
  scrollPaddingEnd?: number;
  scrollPaddingStart?: number;
  useAnimationFrameWithResizeObserver?: boolean;
}

export function useVirtualRows({
  estimateKey,
  overscan = 5,
  overscanAhead = overscan,
  rangeExtractor = defaultRangeExtractor,
  ...options
}: UseVirtualRowsOptions) {
  const extra = overscanAhead - overscan;
  // oxlint-disable-next-line react/incompatible-library
  const virtualizer = useVirtualizer<HTMLElement, Element>({
    ...options,
    overscan,
    rangeExtractor: extra > 0 ? extractAhead : rangeExtractor,
  });

  function extractAhead(range: Range): number[] {
    const direction = virtualizer.scrollDirection;
    return rangeExtractor({
      ...range,
      startIndex:
        direction === 'backward'
          ? Math.max(0, range.startIndex - extra)
          : range.startIndex,
      endIndex:
        direction === 'forward'
          ? Math.min(range.count - 1, range.endIndex + extra)
          : range.endIndex,
    });
  }

  // @tanstack/react-virtual does not rebuild its measurements cache when
  // estimateSize starts returning new values. Without this the total size and item
  // offsets keep using the previous estimates, which desyncs the scroll range.
  useLayoutEffect(() => {
    virtualizer.measure();
  }, [virtualizer, estimateKey]);

  const virtualItems = virtualizer.getVirtualItems();
  const totalSize = virtualizer.getTotalSize();
  const first = virtualItems[0];
  const last = virtualItems[virtualItems.length - 1];

  return {
    virtualizer,
    virtualItems,
    paddingTop: first ? Math.max(0, first.start) : 0,
    paddingBottom: last ? Math.max(0, totalSize - last.end) : 0,
    totalSize,
  };
}
