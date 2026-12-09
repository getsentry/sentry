import {
  createContext,
  useCallback,
  useContext,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type ReactElement,
  type RefObject,
} from 'react';

interface PresenceContextValue {
  /**
   * False once the parent stopped rendering the child and it is only kept
   * mounted for its exit animation.
   */
  isPresent: boolean;
  /**
   * Registers an element whose exit animations must finish before the child
   * is unmounted.
   */
  register: (getElement: () => Element | null) => () => void;
}

const PresenceContext = createContext<PresenceContextValue | null>(null);

interface PresenceProps {
  /**
   * A single element, or a falsy value once it should leave.
   */
  children: ReactElement | false | null | undefined;
}

/**
 * Keeps its child mounted after the parent stops rendering it, until the CSS
 * exit animations of the elements registered with `useExitAnimation` finish.
 *
 * The child is unmounted right away when nothing is animating: no element
 * registered, the exit styles define no animation (for example under
 * `prefers-reduced-motion`), or animations are not supported.
 */
export function Presence({children}: PresenceProps) {
  const present = children || null;
  const [rendered, setRendered] = useState(present);
  const exitTargets = useRef(new Set<() => Element | null>());

  // Remember the last child so it can be rendered while it animates out.
  if (present && rendered !== present) {
    setRendered(present);
  }

  const isPresent = present !== null;
  const isExiting = !isPresent && rendered !== null;

  const register = useCallback((getElement: () => Element | null) => {
    exitTargets.current.add(getElement);
    return () => {
      exitTargets.current.delete(getElement);
    };
  }, []);

  useLayoutEffect(() => {
    if (!isExiting) {
      return;
    }

    // Reading animations flushes styles, so the exit styles applied in this
    // commit have already started theirs.
    const animations = [...exitTargets.current].flatMap(
      getElement => getElement()?.getAnimations?.() ?? []
    );

    if (animations.length === 0) {
      setRendered(null);
      return;
    }

    let cancelled = false;
    Promise.allSettled(animations.map(animation => animation.finished)).then(() => {
      if (!cancelled) {
        setRendered(null);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [isExiting]);

  const context = useMemo(() => ({isPresent, register}), [isPresent, register]);
  const element = present ?? rendered;

  if (!element) {
    return null;
  }

  return <PresenceContext value={context}>{element}</PresenceContext>;
}

/**
 * Whether the nearest `<Presence>` still renders this subtree on purpose.
 * False while it is animating out. True outside of a `<Presence>`.
 */
export function useIsPresent(): boolean {
  return useContext(PresenceContext)?.isPresent ?? true;
}

/**
 * Makes the nearest `<Presence>` wait for the exit animations of the element in
 * `ref`. Returns whether the element is still present: style the exit
 * animation off that, for example with a `data-exiting` attribute.
 */
export function useExitAnimation(ref: RefObject<Element | null>): boolean {
  const context = useContext(PresenceContext);
  const register = context?.register;

  useLayoutEffect(() => register?.(() => ref.current), [register, ref]);

  return context?.isPresent ?? true;
}
