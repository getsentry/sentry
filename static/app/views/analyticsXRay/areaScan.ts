import {AnalyticsAreaContext} from 'sentry/components/analyticsArea';

/**
 * Find the page regions wrapped by each mounted `<AnalyticsArea>`.
 *
 * AnalyticsArea renders only a context provider, so it has no DOM node of its
 * own. Its fiber is found by comparing `fiber.type` with the context object,
 * which works in minified builds where component names are lost. The region is
 * the union of the first DOM nodes below the provider.
 */

type Fiber = {
  child: Fiber | null;
  memoizedProps: unknown;
  return: Fiber | null;
  sibling: Fiber | null;
  stateNode: unknown;
  type: unknown;
};

function isFiber(value: unknown): value is Fiber {
  return !!value && typeof value === 'object' && 'memoizedProps' in value;
}

/**
 * React stores its internals on DOM nodes under keys with a random suffix,
 * such as `__reactContainer$abc123`.
 */
function readReactKey(el: Element, prefix: string): unknown {
  const key = Object.keys(el).find(k => k.startsWith(prefix));
  return key ? Reflect.get(el, key) : undefined;
}

export interface AreaRegion {
  name: string;
  rect: DOMRect;
}

// A full walk is under a millisecond on large pages; the cap only guards
// against a runaway on pathological trees.
const MAX_FIBERS = 100_000;

/**
 * The committed tree of every React root mounted directly in <body>. The
 * container keeps the root's first HostRoot fiber, which may be the stale
 * alternate; `stateNode.current` is the committed one.
 */
function findRootFibers(): Fiber[] {
  const roots: Fiber[] = [];
  for (const el of document.body.children) {
    const hostRoot = readReactKey(el, '__reactContainer$');
    const fiberRoot = isFiber(hostRoot) ? hostRoot.stateNode : null;
    if (fiberRoot && typeof fiberRoot === 'object' && 'current' in fiberRoot) {
      if (isFiber(fiberRoot.current)) {
        roots.push(fiberRoot.current);
      }
    }
  }
  return roots;
}

function topHostElements(provider: Fiber): Element[] {
  const elements: Element[] = [];
  const stack = provider.child ? [provider.child] : [];
  for (let fiber = stack.pop(); fiber; fiber = stack.pop()) {
    if (fiber.sibling) {
      stack.push(fiber.sibling);
    }
    if (fiber.stateNode instanceof Element) {
      elements.push(fiber.stateNode);
    } else if (fiber.child) {
      stack.push(fiber.child);
    }
  }
  return elements;
}

function unionRect(elements: Element[]): DOMRect | null {
  let top = Infinity;
  let left = Infinity;
  let bottom = -Infinity;
  let right = -Infinity;
  for (const el of elements) {
    const rect = el.getBoundingClientRect();
    if (rect.width === 0 && rect.height === 0) {
      continue;
    }
    top = Math.min(top, rect.top);
    left = Math.min(left, rect.left);
    bottom = Math.max(bottom, rect.bottom);
    right = Math.max(right, rect.right);
  }
  if (top === Infinity || bottom < 0 || top > window.innerHeight) {
    return null;
  }
  return new DOMRect(left, top, right - left, bottom - top);
}

export function scanAnalyticsAreas(): AreaRegion[] {
  // Nested areas often wrap the same nodes; keep the most specific name,
  // which is the longest because nested names append to the parent's.
  const byRect = new Map<string, AreaRegion>();
  const stack: Fiber[] = findRootFibers();
  let visited = 0;
  for (let fiber = stack.pop(); fiber && visited < MAX_FIBERS; fiber = stack.pop()) {
    visited++;
    if (fiber.sibling) {
      stack.push(fiber.sibling);
    }
    if (fiber.child) {
      stack.push(fiber.child);
    }
    if (fiber.type !== AnalyticsAreaContext) {
      continue;
    }
    const props = fiber.memoizedProps;
    const name =
      props && typeof props === 'object' && 'value' in props ? props.value : null;
    const rect = typeof name === 'string' ? unionRect(topHostElements(fiber)) : null;
    if (typeof name !== 'string' || !rect) {
      continue;
    }
    const key = [rect.top, rect.left, rect.width, rect.height].map(Math.round).join();
    const existing = byRect.get(key);
    if (!existing || name.length > existing.name.length) {
      byRect.set(key, {name, rect});
    }
  }
  return [...byRect.values()];
}
