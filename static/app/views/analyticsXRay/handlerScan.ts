/**
 * Find, before any click, which interactive elements can emit which
 * analytics events.
 *
 * Event keys are string literals at the call site, and minifiers keep string
 * literals. So the source text of a handler function
 * (`Function.prototype.toString`) still contains `'issue_details.set_priority'`
 * in a production bundle. Handlers reach React as props, and fibers keep the
 * props (`memoizedProps`) in every build. Matching handler source against the
 * set of known event keys tells us what a click can emit, with no change at
 * the call sites.
 *
 * Misses: handlers that call a helper which then tracks (one hop or more),
 * dynamic keys, bound or wrapped functions (`debounce`, `.bind`).
 */

type Fiber = {
  child: Fiber | null;
  memoizedProps: unknown;
  return: Fiber | null;
  sibling: Fiber | null;
  stateNode: unknown;
  type: unknown;
};

// Loose on purpose: only matches that are known event keys count, and real
// keys use hyphens and capitals (`stack-trace.download_clicked`,
// `performance_views.transactionEvents.sort`).
const KEY_LITERAL = /["'`]([\w-]+(?:\.[\w-]+)+)["'`]/g;
const MAX_HOPS = 25;
const INTERACTIVE =
  'button, a, input, select, textarea, [role="button"], [role="menuitem"], [role="tab"], [role="option"], [role="switch"], [role="checkbox"]';

// A Set of keys, or the known-events Map itself, so a scan needs no copy.
type KnownEventKeys = Pick<ReadonlySet<string>, 'has'>;

const sourceKeysCache = new WeakMap<WeakKey, string[]>();

function keysInFunction(fn: WeakKey, known: KnownEventKeys): string[] {
  const cached = sourceKeysCache.get(fn);
  if (cached) {
    return cached;
  }
  const found: string[] = [];
  let source = '';
  try {
    source = Function.prototype.toString.call(fn);
  } catch {
    // Proxies and some host functions refuse toString.
  }
  for (const [, key] of source.matchAll(KEY_LITERAL)) {
    if (key && known.has(key)) {
      found.push(key);
    }
  }
  sourceKeysCache.set(fn, found);
  return found;
}

/**
 * Props can hold handlers a few levels down, such as menu `items` with an
 * `onAction` each, so the scan looks into plain objects and arrays too.
 */
function collectKeys(
  value: unknown,
  known: KnownEventKeys,
  into: Set<string>,
  depth = 0
) {
  try {
    if (typeof value === 'function') {
      for (const key of keysInFunction(value, known)) {
        into.add(key);
      }
      return;
    }
    if (depth > 2 || !value || typeof value !== 'object') {
      return;
    }
    if ('$$typeof' in value || value instanceof Node || value === window) {
      return;
    }
    if (Array.isArray(value)) {
      value.slice(0, 50).forEach(item => collectKeys(item, known, into, depth + 1));
      return;
    }
    for (const [prop, propValue] of Object.entries(value).slice(0, 40)) {
      if (prop === 'children') {
        continue;
      }
      // `analyticsEventName` is the Amplitude name sent alongside the key, not
      // a second event.
      if (prop === 'analyticsEventKey' && typeof propValue === 'string') {
        into.add(propValue);
        continue;
      }
      collectKeys(propValue, known, into, depth + 1);
    }
  } catch {
    // Cross-origin frames and exotic objects throw on property access.
  }
}

function isFiber(value: unknown): value is Fiber {
  return !!value && typeof value === 'object' && 'memoizedProps' in value;
}

/**
 * React stores its fiber on DOM nodes under a key with a random suffix,
 * such as `__reactFiber$abc123`.
 */
function readReactKey(el: Element, prefix: string): unknown {
  const key = Object.keys(el).find(k => k.startsWith(prefix));
  return key ? Reflect.get(el, key) : undefined;
}

function fiberOf(el: Element): Fiber | null {
  const fiber = readReactKey(el, '__reactFiber$');
  return isFiber(fiber) ? fiber : null;
}

export interface ScanResult {
  el: Element;
  keys: string[];
}

/**
 * For each interactive element, read its own props and the props of the
 * components that own it, up to the next DOM element above. That is the code
 * that wraps this element and nothing else, so a key found there belongs to
 * this element.
 */
export function scanInteractiveElements(known: KnownEventKeys): ScanResult[] {
  const results: ScanResult[] = [];
  // While a modal is open (the command palette is one), only its own controls
  // get badges, so badges from the page behind the backdrop do not cover it.
  const dialogs = document.querySelectorAll('[aria-modal="true"]');
  const openDialog = dialogs.length ? dialogs[dialogs.length - 1] : null;
  document.querySelectorAll(INTERACTIVE).forEach(el => {
    if (openDialog && !openDialog.contains(el)) {
      return;
    }
    const fiber = fiberOf(el);
    if (!fiber) {
      return;
    }
    const keys = new Set<string>();
    collectKeys(fiber.memoizedProps, known, keys);
    let owner = fiber.return;
    for (
      let hops = 0;
      owner && !(owner.stateNode instanceof Element) && hops < MAX_HOPS;
      hops++
    ) {
      collectKeys(owner.memoizedProps, known, keys);
      owner = owner.return;
    }
    if (keys.size) {
      results.push({el, keys: [...keys]});
    }
  });
  return results;
}
