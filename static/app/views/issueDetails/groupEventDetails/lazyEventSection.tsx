import {
  Fragment,
  Suspense,
  useCallback,
  useEffect,
  useLayoutEffect,
  useState,
} from 'react';

import {ErrorBoundary} from 'sentry/components/errorBoundary';
import {ISSUE_DETAILS_LAZY_RENDER_OBSERVER_OPTIONS} from 'sentry/components/events/issueDetailsLazyRender';
import {LazyRender} from 'sentry/components/lazyRender';
import {Placeholder} from 'sentry/components/placeholder';
import {useLocation} from 'sentry/utils/useLocation';
import {useIssueDetails, type SectionKey} from 'sentry/views/issueDetails/context';

interface LazyEventSectionProps {
  /**
   * A single `lazy()` element. Its chunk is requested once the section is close
   * to the viewport.
   */
  children: React.ReactElement;
  /**
   * Skip waiting for the viewport, e.g. when the URL opens the section's drawer.
   */
  forceRender?: boolean;
  /**
   * Pass `false` when the caller already wraps the section in an error boundary
   * with its own message, so that one also reports a chunk that fails to load.
   */
  ownErrorBoundary?: boolean;
  /**
   * Reserves the section's anchor and its Jump To entry until the real section
   * mounts. Only pass this when the section is known to render.
   */
  placeholderSectionKey?: SectionKey;
}

/**
 * Lazy components whose chunk has already loaded. Waiting for the viewport only
 * exists to defer the chunk, so once it is here the section renders right away.
 * Otherwise every event change, and every return to the page, would collapse the
 * sections back to placeholders and move whatever the user was looking at.
 */
const loadedSections = new Set<React.ReactElement['type']>();

function OnMount({onMount}: {onMount: () => void}) {
  useEffect(onMount, [onMount]);
  return null;
}

/**
 * Sections that load after a hash jump change the height of the page above the
 * target, so bring the target back into place once they mount.
 */
function restoreHashTarget() {
  const targetId = window.location.hash.slice(1);
  if (targetId) {
    document.getElementById(targetId)?.scrollIntoView();
  }
}

function EventSectionPlaceholder({sectionKey}: {sectionKey: SectionKey}) {
  const {dispatch, navScrollMargin} = useIssueDetails();

  useLayoutEffect(() => {
    dispatch({type: 'UPDATE_EVENT_SECTION', key: sectionKey});
    return () => dispatch({type: 'REMOVE_EVENT_SECTION', key: sectionKey});
  }, [dispatch, sectionKey]);

  return (
    <div id={sectionKey} style={{scrollMarginTop: navScrollMargin}}>
      <Placeholder height="100px" bottomGutter="xl" />
    </div>
  );
}

/**
 * Defers a below-the-fold event section, and the chunk it lives in, until it is
 * scrolled near the viewport.
 */
export function LazyEventSection({
  children,
  forceRender = false,
  ownErrorBoundary = true,
  placeholderSectionKey,
}: LazyEventSectionProps) {
  const location = useLocation();
  const sectionType = children.type;
  const [isInView, setIsInView] = useState(false);
  const markInView = useCallback(() => setIsInView(true), []);
  const [wasLoadedOnMount] = useState(() => loadedSections.has(sectionType));

  // A hash means something is jumping to a section. Every deferred section
  // renders so the ones above the target cannot move it after the scroll.
  const shouldRender = isInView || forceRender || wasLoadedOnMount || !!location.hash;
  const [hasRendered, setHasRendered] = useState(shouldRender);
  if (shouldRender && !hasRendered) {
    setHasRendered(true);
  }

  // Runs once the chunk has loaded and the section is on the page.
  const handleSectionMount = useCallback(() => {
    loadedSections.add(sectionType);
    // A section that rendered in place did not change the height above the target.
    if (!wasLoadedOnMount) {
      restoreHashTarget();
    }
  }, [sectionType, wasLoadedOnMount]);

  const placeholder = placeholderSectionKey ? (
    <EventSectionPlaceholder sectionKey={placeholderSectionKey} />
  ) : null;

  if (hasRendered) {
    const section = (
      <Suspense fallback={placeholder}>
        {children}
        <OnMount onMount={handleSectionMount} />
      </Suspense>
    );
    return ownErrorBoundary ? <ErrorBoundary mini>{section}</ErrorBoundary> : section;
  }

  return (
    <Fragment>
      <LazyRender observerOptions={ISSUE_DETAILS_LAZY_RENDER_OBSERVER_OPTIONS}>
        <OnMount onMount={markInView} />
      </LazyRender>
      {placeholder}
    </Fragment>
  );
}
