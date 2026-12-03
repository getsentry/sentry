import {
  createContext,
  Fragment,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
} from 'react';
import type {ReactNode, RefObject} from 'react';
import {createFocusManager, useFocusManager} from '@react-aria/focus';

import {Container} from '@sentry/scraps/layout';
import {Tabs} from '@sentry/scraps/tabs';

import {t} from 'sentry/locale';

interface SecondaryNavigationPreviewContextValue {
  /**
   * Called when a link in the preview navigates, so the preview can close.
   * Modified clicks that open a new tab or window do not navigate.
   */
  onNavigate: () => void;
  /**
   * Focus the first tab, or the first link without tabs, when the preview opens.
   */
  autoFocus?: boolean;
}

/**
 * Renders a secondary navigation as a preview card instead of a sidebar:
 * without its header, with sections that cannot collapse, and with its tabs
 * shown one at a time.
 */
export const SecondaryNavigationPreviewContext =
  createContext<SecondaryNavigationPreviewContextValue | null>(null);

export function useSecondaryNavigationPreview() {
  return useContext(SecondaryNavigationPreviewContext);
}

/**
 * Whether a click on a preview link navigates in place, rather than opening a
 * new tab or window.
 */
export function isPreviewNavigationClick(event: React.MouseEvent) {
  return !event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey;
}

export interface SecondaryNavigationTab {
  content: ReactNode;
  id: string;
  label: string;
}

interface SecondaryNavigationPreviewBodyProps {
  children?: ReactNode;
  tabs?: readonly SecondaryNavigationTab[];
}

export function SecondaryNavigationPreviewBody({
  children,
  tabs,
}: SecondaryNavigationPreviewBodyProps) {
  const preview = useSecondaryNavigationPreview();
  const focusManager = useFocusManager();
  const focused = useRef(false);
  const [selectedId, setSelectedId] = useState<string>();
  const selectedTab = tabs?.find(tab => tab.id === selectedId) ?? tabs?.[0];
  const showTabs = (tabs?.length ?? 0) > 1;

  const focusOnOpen = useCallback(
    (contentRef: RefObject<HTMLDivElement | null>) => {
      if (preview?.autoFocus && !focused.current) {
        const manager = showTabs ? focusManager : createFocusManager(contentRef);
        focused.current = Boolean(manager?.focusFirst());
      }
    },
    [focusManager, preview?.autoFocus, showTabs]
  );

  if (!tabs || !selectedTab) {
    return <PreviewContent focusOnOpen={focusOnOpen}>{children}</PreviewContent>;
  }

  // Keep the first panel mounted when a second tab loads so its links keep focus.
  return (
    <Tabs
      aria-label={t('Navigation sections')}
      size="sm"
      value={selectedTab.id}
      onChange={setSelectedId}
    >
      {({TabList, TabPanels}) => (
        <Fragment>
          <Container hidden={!showTabs} borderBottomColor="primary" padding="0 md">
            <TabList>
              {tabs.map(({id, label}) => (
                <TabList.Item key={id}>{label}</TabList.Item>
              ))}
            </TabList>
          </Container>
          <TabPanels>
            {tabs.map(({id, content}) => (
              <TabPanels.Item key={id}>
                <PreviewContent focusOnOpen={focusOnOpen}>{content}</PreviewContent>
              </TabPanels.Item>
            ))}
          </TabPanels>
        </Fragment>
      )}
    </Tabs>
  );
}

function PreviewContent({
  children,
  focusOnOpen,
}: {
  children: ReactNode;
  focusOnOpen: (ref: RefObject<HTMLDivElement | null>) => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => focusOnOpen(ref), [focusOnOpen]);

  return (
    <Container ref={ref} padding="0 md">
      {children}
    </Container>
  );
}
