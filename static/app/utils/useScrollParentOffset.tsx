import {useLayoutEffect, useState, type RefObject} from 'react';
import {getScrollParent} from '@react-aria/utils';

import {getOffsetRect} from './getOffsetRect';

/**
 * Finds the element that scrolls `ref`, and how far `ref` sits below the top of
 * its scrolled content. Use it to virtualize a list that shares its scroller with
 * other content, or that doesn't know which element scrolls it.
 *
 * `useElementOffset` compares two known elements by their position on screen, so
 * its result depends on how far the content is scrolled. This one's does not.
 */
export function useScrollParentOffset(ref: RefObject<HTMLElement | null>) {
  const [state, setState] = useState<{offset: number; scrollElement: HTMLElement | null}>(
    {offset: 0, scrollElement: null}
  );

  useLayoutEffect(() => {
    const element = ref.current;
    if (!element) {
      return () => {};
    }
    const scrollElement = getScrollParent(element) as HTMLElement;

    const measure = () => {
      const offset = Math.round(
        getOffsetRect(element, scrollElement).top + scrollElement.scrollTop
      );
      setState(prev =>
        prev.offset === offset && prev.scrollElement === scrollElement
          ? prev
          : {offset, scrollElement}
      );
    };
    measure();

    // A collapsible section shifts its content while its height animates, so watch
    // every element between the list and the scroller, not only the list.
    const observer = new ResizeObserver(measure);
    for (
      let node: HTMLElement | null = element;
      node && node !== scrollElement;
      node = node.parentElement
    ) {
      observer.observe(node);
    }
    return () => observer.disconnect();
  }, [ref]);

  return state;
}
