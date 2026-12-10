import {useCallback, useRef, useState} from 'react';

function maybeCleanupObserver(
  observerRef: React.MutableRefObject<IntersectionObserver | null>
) {
  if (!observerRef.current) {
    return;
  }

  observerRef.current.disconnect();
  observerRef.current = null;
}

function supportsIntersectionObserver(): boolean {
  return 'IntersectionObserver' in window;
}

function getScrollParent(node: HTMLElement): HTMLElement | null {
  for (let parent = node.parentElement; parent; parent = parent.parentElement) {
    const {overflow, overflowX, overflowY} = window.getComputedStyle(parent);
    if (/(auto|scroll)/.test(overflow + overflowX + overflowY)) {
      return parent;
    }
  }
  return null;
}

const DEFAULT_OPTIONS: IntersectionObserverInit = {
  root: null,
  rootMargin: '0px',
  threshold: 0,
};

export interface LazyRenderProps {
  children: React.ReactNode;
  containerHeight?: number;
  /**
   * When true, skips lazy loading and renders children immediately.
   */
  disabled?: boolean;
  observeScrollParent?: boolean;
  observerOptions?: Partial<IntersectionObserverInit>;
  unmountWhenHidden?: boolean;
  /**
   * Removes the wrapping div once visible
   */
  withoutContainer?: boolean;
}

/**
 * A component that renders its children when it becomes visible in the viewport.
 * If the browser doesn't support IntersectionObserver, the children are rendered immediately.
 *
 * @param props
 * @param props.children
 */
export function LazyRender(props: LazyRenderProps) {
  // If disabled or the browser doesn't support IntersectionObserver, render the children immediately.
  const [visible, setVisible] = useState(
    !!props.disabled || !supportsIntersectionObserver()
  );
  const [hiddenHeight, setHiddenHeight] = useState<number | undefined>(undefined);
  const observerRef = useRef<IntersectionObserver | null>(null);
  const keepObserving = !props.disabled && !!props.unmountWhenHidden;

  const onRefNode = useCallback(
    (node: HTMLDivElement | null) => {
      maybeCleanupObserver(observerRef);
      if (!node || (visible && !keepObserving) || !supportsIntersectionObserver()) {
        return;
      }

      const observerOptions: IntersectionObserverInit = {
        ...DEFAULT_OPTIONS,
        ...(props.observeScrollParent && {root: getScrollParent(node)}),
        ...props.observerOptions,
      };

      observerRef.current = new IntersectionObserver(entries => {
        const entry = entries.at(-1);
        if (entry?.isIntersecting) {
          setVisible(true);
        } else if (entry && keepObserving) {
          // Keeps the rendered height so hiding can't shift layout and re-show it
          setHiddenHeight(entry.boundingClientRect.height);
          setVisible(false);
        }
      }, observerOptions);
      observerRef.current.observe(node);
    },
    [visible, keepObserving, props.observeScrollParent, props.observerOptions]
  );

  if (visible && props.withoutContainer) {
    return props.children;
  }

  const placeholderHeight = hiddenHeight ?? props.containerHeight;

  return (
    <div
      ref={onRefNode}
      style={
        !visible && typeof placeholderHeight === 'number'
          ? {height: placeholderHeight}
          : undefined
      }
    >
      {visible ? props.children : null}
    </div>
  );
}
