import {
  createContext,
  Fragment,
  useContext,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type ComponentProps,
  type ReactNode,
} from 'react';
import type {To} from 'react-router';
import type {useSortable} from '@dnd-kit/sortable';
import {css, keyframes, useTheme} from '@emotion/react';
import styled from '@emotion/styled';
import {mergeProps, mergeRefs, useObjectRef} from '@react-aria/utils';
import {IconChevron} from '@sentry/icons/chevron';
import {IconClose} from '@sentry/icons/close';
import {IconGrabbable} from '@sentry/icons/grabbable';

import {FeatureBadge, type FeatureBadgeProps} from '@sentry/scraps/badge';
import {Button} from '@sentry/scraps/button';
import {Container, Flex, Grid, Stack} from '@sentry/scraps/layout';
import {Link, type LinkProps} from '@sentry/scraps/link';
import {Separator} from '@sentry/scraps/separator';
import {Text} from '@sentry/scraps/text';

import {ProjectsBadge} from 'sentry/components/core/badge/projectsBadge';
import {useHovercardContext} from 'sentry/components/hovercard';
import {t} from 'sentry/locale';
import {trackAnalytics} from 'sentry/utils/analytics';
import type {NavigationItemClicked} from 'sentry/utils/analytics/navigationAnalyticsEvents';
import {useLocalStorageState} from 'sentry/utils/useLocalStorageState';
import {useLocation} from 'sentry/utils/useLocation';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useResizable} from 'sentry/utils/useResizable';
import {useSyncedLocalStorageState} from 'sentry/utils/useSyncedLocalStorageState';
import {
  NAVIGATION_SECONDARY_SIDEBAR_DATA_ATTRIBUTE,
  NAVIGATION_SIDEBAR_SECONDARY_WIDTH_LOCAL_STORAGE_KEY,
  PRIMARY_HEADER_HEIGHT,
  SECONDARY_SIDEBAR_MAX_WIDTH,
  SECONDARY_SIDEBAR_MIN_WIDTH,
  SECONDARY_SIDEBAR_WIDTH,
  SIDEBAR_NAVIGATION_SOURCE,
} from 'sentry/views/navigation/constants';
import {
  NAVIGATION_TOUR_CONTENT,
  NavigationTour,
  NavigationTourElement,
  useNavigationTour,
  type NavigationTourElementProps,
} from 'sentry/views/navigation/navigationTour';
import {useNavigationTrayAnalyticsParams} from 'sentry/views/navigation/navigationTrayAnalytics';
import {isPrimaryNavigationLinkActive} from 'sentry/views/navigation/primary/components';
import {usePrimaryNavigation} from 'sentry/views/navigation/primaryNavigationContext';
import {useSecondaryNavigation} from 'sentry/views/navigation/secondaryNavigationContext';
import {useSettingsNavigation} from 'sentry/views/navigation/useSettingsNavigation';

import {
  isPreviewNavigationClick,
  SecondaryNavigationPreviewBody,
  SecondaryNavigationPreviewContext,
  type SecondaryNavigationTab,
  useSecondaryNavigationPreview,
} from './preview';
import {useSecondaryNavigationToggle} from './useSecondaryNavigationToggle';

const LEADING_SLOT_SIZE = '24px';
/** The padding from the panel edge to the link backgrounds, shared by the header and body. */
const PANEL_PADDING_X = 'xs';
/** The padding from a link's background to its content, shared by link rows and the header title. */
const ITEM_PADDING_X = 'md';

interface SecondarySidebarProps {
  children: ReactNode;
  ref?: React.Ref<HTMLDivElement>;
}

function SecondarySidebar({children, ref}: SecondarySidebarProps) {
  const {currentStepId} = useNavigationTour();
  const stepId = currentStepId ?? NavigationTour.ISSUES;

  return (
    <SecondarySidebarWrapper
      id={stepId}
      description={NAVIGATION_TOUR_CONTENT[stepId].description}
      title={NAVIGATION_TOUR_CONTENT[stepId].title}
    >
      {({ref: tourRef, ...props}) => (
        <SecondarySidebarPanel {...props} tourRef={tourRef} sidebarRef={ref}>
          {children}
        </SecondarySidebarPanel>
      )}
    </SecondarySidebarWrapper>
  );
}

interface SecondarySidebarPanelProps {
  children: ReactNode;
  tourRef: React.Ref<HTMLDivElement>;
  'aria-expanded'?: boolean;
  className?: string;
  sidebarRef?: React.Ref<HTMLDivElement>;
}

function SecondarySidebarPanel({
  children,
  tourRef,
  sidebarRef,
  'aria-expanded': _ariaExpanded,
  ...props
}: SecondarySidebarPanelProps) {
  // One stable ref for both the resizer and the tour. The tour keeps this element
  // in state, so a new ref on every render would detach and reattach it, which
  // re-renders the tour and can hit React's update depth limit.
  const containerRef = useObjectRef(
    useMemo(() => mergeRefs(tourRef, sidebarRef), [tourRef, sidebarRef])
  );
  const resizeHandleRef = useRef<HTMLDivElement>(null);
  const {layout, activeGroup, hoverBehavior} = usePrimaryNavigation();
  // Group switches only animate to smooth over hover swaps, which previews replace.
  const animateGroupSwitch = hoverBehavior === 'activate';
  const isSettingsNavigation = useSettingsNavigation();
  // Only a group switch animates: not the first render, and not the swap
  // between the app and settings navigation.
  const [groupSwitch, setGroupSwitch] = useState({
    group: activeGroup,
    isSettingsNavigation,
    animate: false,
  });
  if (
    groupSwitch.group !== activeGroup ||
    groupSwitch.isSettingsNavigation !== isSettingsNavigation
  ) {
    setGroupSwitch({
      group: activeGroup,
      isSettingsNavigation,
      animate: groupSwitch.isSettingsNavigation === isSettingsNavigation,
    });
  }

  const [secondarySidebarWidth, setSecondarySidebarWidth] = useSyncedLocalStorageState(
    NAVIGATION_SIDEBAR_SECONDARY_WIDTH_LOCAL_STORAGE_KEY,
    SECONDARY_SIDEBAR_WIDTH
  );

  const {onMouseDown: handleStartResize, size} = useResizable({
    ref: containerRef,
    initialSize: secondarySidebarWidth,
    minWidth: SECONDARY_SIDEBAR_MIN_WIDTH,
    maxWidth: SECONDARY_SIDEBAR_MAX_WIDTH,
    onResizeEnd: newWidth => {
      setSecondarySidebarWidth(newWidth);
    },
  });

  const isMobile = layout === 'mobile';

  return (
    // aria-expanded is omitted here because TourGuide passes it via useOverlay's
    // triggerProps (designed for button/disclosure triggers), but this element is
    // a plain container div with no role that supports aria-expanded. Spreading it
    // would cause a Lighthouse a11y violation: aria-expanded is invalid on a div
    // without a matching ARIA role.
    <Container
      height="100%"
      right="0"
      {...mergeProps(props, {[NAVIGATION_SECONDARY_SIDEBAR_DATA_ATTRIBUTE]: true})}
      width={isMobile ? '100%' : `${size}px`}
      ref={isMobile ? undefined : containerRef}
    >
      <GroupSwitchContainer
        key={`${isSettingsNavigation ? 'settings' : 'app'}:${activeGroup}`}
        data-animate={animateGroupSwitch && groupSwitch.animate ? '' : undefined}
      >
        <Grid
          rows="auto 1fr auto"
          role="navigation"
          aria-label="Secondary Navigation"
          height="100%"
        >
          {children}
        </Grid>
        <Container
          top="0"
          right="0"
          bottom="0"
          width="8px"
          radius="lg"
          position="absolute"
          display={isMobile ? 'none' : undefined}
        >
          {p => (
            <ResizeHandle
              {...p}
              ref={resizeHandleRef}
              onMouseDown={handleStartResize}
              onDoubleClick={() => {
                setSecondarySidebarWidth(SECONDARY_SIDEBAR_WIDTH);
              }}
              atMinWidth={size === SECONDARY_SIDEBAR_MIN_WIDTH}
              atMaxWidth={size === SECONDARY_SIDEBAR_MAX_WIDTH}
            />
          )}
        </Container>
      </GroupSwitchContainer>
    </Container>
  );
}

const groupSwitchSlideIn = keyframes`
  from {
    opacity: 0;
    transform: translateX(-6px);
  }
`;

const groupSwitchFadeIn = keyframes`
  from {
    opacity: 0;
  }
`;

const GroupSwitchContainer = styled('div')`
  position: relative;
  width: 100%;
  height: 100%;

  &[data-animate] {
    animation: ${groupSwitchSlideIn} 60ms ease-out;

    @media (prefers-reduced-motion: reduce) {
      animation-name: ${groupSwitchFadeIn};
    }
  }
`;

function SecondarySidebarWrapper(props: NavigationTourElementProps) {
  const theme = useTheme();

  return (
    <Container
      background="secondary"
      borderRightColor="primary"
      position="relative"
      height="100%"
    >
      {p => (
        <NavigationTourElement
          {...mergeProps(p, props)}
          style={{zIndex: theme.zIndex.sidebarPanel}}
        />
      )}
    </Container>
  );
}

const ResizeHandle = styled('div')<{atMaxWidth: boolean; atMinWidth: boolean}>`
  z-index: ${p => p.theme.zIndex.dragHandle};
  cursor: ${p => (p.atMinWidth ? 'e-resize' : p.atMaxWidth ? 'w-resize' : 'ew-resize')};

  &:hover,
  &:active {
    &::after {
      background: ${p => p.theme.tokens.graphics.accent.vibrant};
    }
  }

  &::after {
    content: '';
    position: absolute;
    right: -2px;
    top: 0;
    bottom: 0;
    width: 4px;
    opacity: 0.8;
    background: transparent;
    transition: background ${p => p.theme.motion.smooth.slow} 0.1s;
  }
`;

interface SecondaryNavigationListProps extends Pick<
  React.HTMLAttributes<HTMLUListElement>,
  'onFocus' | 'onPointerDown' | 'onPointerEnter'
> {
  children: ReactNode;
  ref?: React.Ref<HTMLUListElement>;
}

function SecondaryNavigationList({children, ...props}: SecondaryNavigationListProps) {
  return (
    <Stack as="ul" margin="0" padding="0" width="100%" gap="2xs" {...props}>
      {children}
    </Stack>
  );
}

interface SecondaryNavigationListItemProps {
  children: ReactNode;
}

function SecondaryNavigationListItem(props: SecondaryNavigationListItemProps) {
  return (
    <Container as="li" style={{listStyleType: 'none'}}>
      {props.children}
    </Container>
  );
}

interface SecondaryNavigationItemProps extends Omit<LinkProps, 'ref' | 'to'> {
  children: ReactNode;
  to: To;
  /**
   * Will display the link as active under the given path. Pass a list of paths
   * to display the link as active when any of them match.
   */
  activeTo?: To | To[];
  analyticsItemName?: string;
  /**
   * Extra parameters sent with `navigation.secondary_item_clicked`. Only used
   * when `analyticsItemName` is set.
   */
  analyticsParams?: Omit<NavigationItemClicked, 'item'>;
  /**
   * When passed, will not show the link as active for descendant paths.
   * Same as the RR6 `NavLink` `end` prop.
   */
  end?: boolean;
  isActive?: boolean;
  /** Content centered in a reserved 24px by 24px slot, including when empty. */
  leadingItems?: ReactNode;
  trailingItems?: ReactNode;
}

interface SecondaryNavigationHeaderProps {
  children?: ReactNode;
}

function SecondaryNavigationHeader(props: SecondaryNavigationHeaderProps) {
  const {layout} = usePrimaryNavigation();
  const isMobile = layout === 'mobile';
  const preview = useSecondaryNavigationPreview();

  if (preview) {
    return null;
  }

  return (
    <Grid
      columns="minmax(0, 1fr) auto"
      align="center"
      borderBottomColor="primary"
      height={`${PRIMARY_HEADER_HEIGHT}px`}
      padding={isMobile ? 'md lg' : `0 ${PANEL_PADDING_X}`}
    >
      {props.children}
      <SecondaryNavigationToggle />
    </Grid>
  );
}

function SecondaryNavigationHeaderTitle({children}: {children: ReactNode}) {
  return (
    <Flex
      align="center"
      height="32px"
      minWidth="0"
      paddingLeft={ITEM_PADDING_X}
      paddingRight={ITEM_PADDING_X}
    >
      <Text size="md" bold ellipsis>
        {children}
      </Text>
    </Flex>
  );
}

function SecondaryNavigationToggle() {
  const {layout} = usePrimaryNavigation();
  const {collapsible, view} = useSecondaryNavigation();
  const isCollapsed = view !== 'expanded';
  const toggleProps = useSecondaryNavigationToggle();

  if (!collapsible) {
    return null;
  }

  if (layout === 'mobile') {
    return (
      <Button
        size="sm"
        icon={<IconClose />}
        aria-label={toggleProps['aria-label']}
        onClick={toggleProps.onClick}
        variant="transparent"
      />
    );
  }

  return (
    <Button
      size="sm"
      {...toggleProps}
      variant={isCollapsed ? 'primary' : 'transparent'}
    />
  );
}

type SecondaryNavigationBodyProps =
  | {children: ReactNode; tabs?: never}
  | {tabs: ReadonlyArray<SecondaryNavigationTab | false>; children?: never};

function SecondaryNavigationBody(props: SecondaryNavigationBodyProps) {
  const preview = useSecondaryNavigationPreview();
  const tabs = props.tabs?.filter(tab => tab !== false);

  if (preview) {
    return (
      <SecondaryNavigationPreviewBody tabs={tabs}>
        {props.children}
      </SecondaryNavigationPreviewBody>
    );
  }

  return (
    <Container
      overflow="auto"
      overscrollBehavior="contain"
      padding={`md ${PANEL_PADDING_X}`}
    >
      {tabs
        ? tabs.map(({id, content}, index) => (
            <Fragment key={id}>
              {index > 0 && <SecondaryNavigationSeparator />}
              {content}
            </Fragment>
          ))
        : props.children}
    </Container>
  );
}

interface SectionTitleProps {
  canCollapse: boolean;
  children: ReactNode;
  isCollapsed: boolean;
  setIsCollapsed: (isCollapsed: boolean) => void;
}

function SecondaryNavigationRow(props: ComponentProps<typeof Grid>) {
  return (
    <Grid
      align="center"
      position="relative"
      height="32px"
      padding={`0 ${ITEM_PADDING_X}`}
      radius="md"
      {...props}
      columns={`${LEADING_SLOT_SIZE} minmax(0, 1fr)`}
      gap="xs"
    />
  );
}

function SectionTitle(props: SectionTitleProps) {
  // The leading slot and padding match `SecondaryNavigation.Link`, so the
  // chevron and title line up with the leading slot and label of each link.
  const content = (
    <Fragment>
      <SecondaryNavigationLeadingSlot>
        {props.canCollapse ? (
          <IconChevron
            direction={props.isCollapsed ? 'right' : 'down'}
            size="md"
            aria-hidden="true"
          />
        ) : null}
      </SecondaryNavigationLeadingSlot>
      <Container minWidth="0" width="100%">
        <Text as="div" bold ellipsis align="left" density="fixed">
          {props.children}
        </Text>
      </Container>
    </Fragment>
  );

  if (!props.canCollapse) {
    return (
      <SecondaryNavigationRow width="100%" padding="0 xs 0 md" radius="0">
        {content}
      </SecondaryNavigationRow>
    );
  }

  return (
    <Flex width="100%" padding="0" height="32px" justify="start">
      {flexProps => (
        <Button
          {...flexProps}
          size="sm"
          variant="transparent"
          aria-expanded={!props.isCollapsed}
          onClick={() => props.setIsCollapsed(!props.isCollapsed)}
        >
          <SecondaryNavigationRow
            width="100%"
            flex="1"
            minWidth="0"
            justifyItems="start"
            radius="0"
          >
            {content}
          </SecondaryNavigationRow>
        </Button>
      )}
    </Flex>
  );
}

interface SecondaryNavigationSectionProps {
  children: ReactNode;
  id: string;
  /**
   * The title is the collapse toggle, so only titled sections can collapse.
   */
  title?: ReactNode;
}

function SecondaryNavigationSection(props: SecondaryNavigationSectionProps) {
  const {layout} = usePrimaryNavigation();
  const [isCollapsedState, setIsCollapsedState] = useLocalStorageState(
    `secondary-nav-section-${props.id}-collapsed`,
    false
  );
  const isPreview = useSecondaryNavigationPreview() !== null;
  const canCollapse = !isPreview && layout === 'sidebar' && !!props.title;
  const isCollapsed = canCollapse ? isCollapsedState : false;

  return (
    <Container data-nav-section>
      {props.title && !isPreview ? (
        <SectionTitle
          canCollapse={canCollapse}
          isCollapsed={isCollapsed}
          setIsCollapsed={setIsCollapsedState}
        >
          {props.title}
        </SectionTitle>
      ) : null}
      <Collapsible collapsed={isCollapsed} disabled={!canCollapse}>
        {props.children}
      </Collapsible>
    </Container>
  );
}

function SecondaryNavigationLink({
  analyticsItemName,
  analyticsParams,
  children,
  to,
  activeTo = to,
  isActive: incomingIsActive,
  end = false,
  leadingItems,
  trailingItems,
  onClick,
  ...linkProps
}: SecondaryNavigationItemProps) {
  const organization = useOrganization({allowNull: true});
  const location = useLocation();
  const activeToList = Array.isArray(activeTo) ? activeTo : [activeTo];
  const isActive =
    incomingIsActive ??
    activeToList.some(path =>
      isPrimaryNavigationLinkActive(path, location.pathname, {end})
    );

  const {layout, features} = usePrimaryNavigation();
  const {reset: closeCollapsedNavigationHovercard} = useHovercardContext();
  const {setView} = useSecondaryNavigation();
  const preview = useSecondaryNavigationPreview();
  const getTrayAnalyticsParams = useNavigationTrayAnalyticsParams();
  const isMobile = layout === 'mobile';

  const sharedLinkProps = {
    ...linkProps,
    state: {source: SIDEBAR_NAVIGATION_SOURCE},
    to,
    'aria-current': isActive ? ('page' as const) : undefined,
    onClick: (e: React.MouseEvent<HTMLAnchorElement>) => {
      if (analyticsItemName) {
        trackAnalytics('navigation.secondary_item_clicked', {
          ...analyticsParams,
          ...getTrayAnalyticsParams(),
          item: analyticsItemName,
          organization,
        });
      }

      // When this is rendered inside a hovercard (when the nav is collapsed)
      // this will dismiss it when clicking on a link.
      closeCollapsedNavigationHovercard();

      // On touch mobile devices, close the nav panel when navigating to a secondary item.
      // MobileNavigation watches for view === 'collapsed' and calls setIsOpen(false).
      if (isMobile && !features.hover) {
        setView('collapsed');
      }

      if (preview && isPreviewNavigationClick(e)) {
        preview.onNavigate();
      }

      onClick?.(e);
    },
  };

  return (
    <SecondaryNavigationRow>
      {gridProps => (
        <SidebarNavigationLink {...mergeProps(sharedLinkProps, gridProps)}>
          <SecondaryNavigationLeadingSlot>{leadingItems}</SecondaryNavigationLeadingSlot>
          <Flex align="center" gap="xs" minWidth="0">
            <Container flex="1" minWidth="0">
              <Text ellipsis variant="inherit">
                {children}
              </Text>
            </Container>
            {trailingItems}
          </Flex>
        </SidebarNavigationLink>
      )}
    </SecondaryNavigationRow>
  );
}

interface SecondaryNavigationLeadingSlotProps {
  children?: ReactNode;
}

/**
 * Fixed-width gutter before a link label, shared with section chevrons.
 */
function SecondaryNavigationLeadingSlot(props: SecondaryNavigationLeadingSlotProps) {
  return (
    <Flex
      as="span"
      align="center"
      justify="center"
      width={LEADING_SLOT_SIZE}
      height={LEADING_SLOT_SIZE}
      flexShrink={0}
    >
      {props.children}
    </Flex>
  );
}

function SecondaryNavigationSeparator() {
  const isPreview = useSecondaryNavigationPreview() !== null;

  // Preview sections have no titles to indent under, so the separator spans the
  // full width of the links, like the tab list border above them.
  if (isPreview) {
    return (
      <Container padding="md 0">
        <Separator orientation="horizontal" borderColor="secondary" />
      </Container>
    );
  }

  return (
    <SecondaryNavigationRow height="auto" padding="md" radius="0">
      <Container column="2" minWidth="0">
        <Separator orientation="horizontal" borderColor="secondary" />
      </Container>
    </SecondaryNavigationRow>
  );
}

interface SecondaryNavigationProjectIconProps {
  projectPlatforms: string[];
  allProjects?: boolean;
}

function SecondaryNavigationProjectIcon(props: SecondaryNavigationProjectIconProps) {
  return (
    // Keep the 18×18 nav-specific outer Stack; ProjectsBadge renders at 16×16 inside it.
    <Stack
      flexShrink={0}
      justify="center"
      align="center"
      width="18px"
      height="18px"
      position="relative"
      data-project-icon
      aria-hidden="true"
    >
      <ProjectsBadge
        projectPlatforms={props.projectPlatforms}
        allProjects={props.allProjects}
      />
    </Stack>
  );
}

interface CollapsibleProps {
  children: React.ReactNode;
  collapsed: boolean;
  disabled?: boolean;
}

const COLLAPSE_DURATION_MS = 300;

function Collapsible(props: CollapsibleProps) {
  const [wasCollapsed, setWasCollapsed] = useState(props.collapsed);
  const [transition, setTransition] = useState<'expanding' | 'collapsing' | null>(null);
  if (wasCollapsed !== props.collapsed) {
    setWasCollapsed(props.collapsed);
    setTransition(props.collapsed ? 'collapsing' : 'expanding');
  }

  useEffect(() => {
    if (transition === null) {
      return;
    }
    const timer = window.setTimeout(() => setTransition(null), COLLAPSE_DURATION_MS);
    return () => window.clearTimeout(timer);
  }, [transition]);

  if (props.disabled) {
    return props.children;
  }

  // Collapsed content stays mounted until it has finished collapsing.
  if (props.collapsed && transition !== 'collapsing') {
    return null;
  }

  return (
    <CollapsibleRows data-transition={transition ?? undefined}>
      {/*
        The column-reverse is what creates the "folder" animation effect, where children "fall out" of the header
        when un-collapsed, and are "sucked in" to the header when collapsed, rather than a standard accordion effect.
      */}
      <Flex
        direction="column-reverse"
        minHeight="0"
        minWidth="0"
        // Outside of a transition, focus rings and other content may extend beyond the section.
        overflow={transition ? 'hidden' : undefined}
      >
        {/*
          We need to wrap the children in a div to prevent the parent's flex-direction: column-reverse
          from applying to the children, which may cause the children's order to be reversed
        */}
        <div>{props.children}</div>
      </Flex>
    </CollapsibleRows>
  );
}

const expandRows = keyframes`
  from {
    grid-template-rows: 0fr;
  }
`;

const collapseRows = keyframes`
  to {
    grid-template-rows: 0fr;
  }
`;

const CollapsibleRows = styled('div')`
  display: grid;
  grid-template-rows: 1fr;
  grid-template-columns: minmax(0, 1fr);

  &[data-transition] {
    animation: ${COLLAPSE_DURATION_MS}ms cubic-bezier(0.32, 0.72, 0, 1) both;
  }
  &[data-transition='expanding'] {
    animation-name: ${expandRows};
  }
  &[data-transition='collapsing'] {
    animation-name: ${collapseRows};
  }
`;

type SortableItem = ReturnType<typeof useSortable>;

interface ReorderableItemContextValue {
  attributes: React.HTMLAttributes<HTMLElement>;
  isDragging: boolean;
  listeners: SortableItem['listeners'];
  setActivatorNodeRef: SortableItem['setActivatorNodeRef'];
}

export const ReorderableItemContext = createContext<ReorderableItemContextValue | null>(
  null
);

function useReorderableItemContext() {
  const ctx = useContext(ReorderableItemContext);
  if (!ctx) {
    throw new Error(
      'SecondaryNavigation.ReorderableLink must be used within SecondaryNavigation.ReorderableList'
    );
  }
  return ctx;
}

// What the grab handle gets until the drag and drop code has loaded. The handle
// stays reachable by keyboard, and focusing it loads the real thing.
const INERT_REORDERABLE_ITEM: ReorderableItemContextValue = {
  attributes: {role: 'button', tabIndex: 0, 'aria-roledescription': 'sortable'},
  isDragging: false,
  listeners: undefined,
  setActivatorNodeRef: () => {},
};

interface ReorderableListItemContainerProps {
  children: ReactNode;
  isDragging?: boolean;
  ref?: React.Ref<HTMLLIElement>;
  style?: React.CSSProperties;
}

export function ReorderableListItemContainer({
  children,
  isDragging = false,
  ref,
  style,
}: ReorderableListItemContainerProps) {
  return (
    <Container
      as="li"
      radius="md"
      position="relative"
      background={isDragging ? 'secondary' : undefined}
      ref={ref}
      data-is-dragging={isDragging ? true : undefined}
      css={reorderableHandleCoordination}
      style={{listStyleType: 'none', zIndex: isDragging ? 1 : undefined, ...style}}
    >
      {children}
    </Container>
  );
}

// Render the handle as a sibling of the link, not a child. The browser fires a
// click after a drag, targeted at the common ancestor of mouse-down and mouse-up.
// Mouse-down is on the handle, so keeping it outside the <a> means that click
// can never target the link and navigate. The icon/handle hover swap lives on
// the <li> because it's the only element containing both.
const reorderableHandleCoordination = css`
  [data-reorderable-handle-slot] {
    transition:
      opacity 150ms ease,
      scale 150ms ease;
  }

  &:hover [data-drag-icon],
  &:has(:focus-visible) [data-drag-icon],
  &[data-is-dragging] [data-drag-icon] {
    opacity: 1;
    pointer-events: auto;
  }

  &:hover [data-reorderable-handle-slot],
  &:has(:focus-visible) [data-reorderable-handle-slot],
  &[data-is-dragging] [data-reorderable-handle-slot] {
    opacity: 0;
    scale: 0.95;
  }
`;

export interface SecondaryNavigationReorderableListProps<
  T extends {id: string | number},
> {
  children: (item: T) => ReactNode;
  items: T[];
  onDragEnd: (items: T[]) => void;
}

type SortableListComponent =
  typeof import('./reorderableListSortable').SortableReorderableList;

let loadedSortableList: SortableListComponent | undefined;
let sortableListPromise: Promise<SortableListComponent> | undefined;

function loadSortableList(): Promise<SortableListComponent> {
  sortableListPromise ??= import('./reorderableListSortable')
    .then(module => {
      loadedSortableList = module.SortableReorderableList;
      return loadedSortableList;
    })
    .catch(error => {
      sortableListPromise = undefined;
      throw error;
    });
  return sortableListPromise;
}

const REORDERABLE_FOCUSABLE_SELECTOR = 'a[href], button, [tabindex]';

/**
 * Renders the list without drag and drop until the user hovers or focuses it,
 * so pages that show the list do not have to fetch dnd-kit up front.
 */
function SecondaryNavigationReorderableList<T extends {id: string | number}>(
  props: SecondaryNavigationReorderableListProps<T>
) {
  const listRef = useRef<HTMLUListElement>(null);
  const [SortableList, setSortableList] = useState(() => loadedSortableList);
  // Swapping in the sortable list remounts the items, which drops focus.
  const focusToRestore = useRef<{focusable: number; item: number} | null>(null);

  // Settles once a press that started on the list has been released.
  const pressReleased = useRef<Promise<void> | null>(null);

  function trackPress() {
    pressReleased.current = new Promise(resolve => {
      const controller = new AbortController();
      const release = () => {
        controller.abort();
        // The click is dispatched right after the release, so wait a task for it.
        window.setTimeout(() => {
          pressReleased.current = null;
          resolve();
        });
      };
      window.addEventListener('pointerup', release, {signal: controller.signal});
      window.addEventListener('pointercancel', release, {signal: controller.signal});
    });
  }

  function activate() {
    loadSortableList().then(
      async component => {
        // Remounting the items between a press and its release would swallow
        // the click on a link that was pressed while the chunk was loading.
        await pressReleased.current;
        const list = listRef.current;
        const active = document.activeElement;
        const item = active?.closest('li');
        if (list && active && item && list.contains(active)) {
          focusToRestore.current = {
            item: Array.prototype.indexOf.call(list.children, item),
            focusable: Array.prototype.indexOf.call(
              item.querySelectorAll(REORDERABLE_FOCUSABLE_SELECTOR),
              active
            ),
          };
        }
        setSortableList(() => component);
      },
      // The list keeps working as plain links, the next hover tries again.
      () => {}
    );
  }

  useLayoutEffect(() => {
    const position = focusToRestore.current;
    if (!SortableList || !position) {
      return;
    }
    focusToRestore.current = null;
    listRef.current?.children[position.item]
      ?.querySelectorAll<HTMLElement>(REORDERABLE_FOCUSABLE_SELECTOR)
      [position.focusable]?.focus();
  }, [SortableList]);

  if (SortableList) {
    return <SortableList {...props} listRef={listRef} />;
  }

  return (
    <SecondaryNavigationList
      ref={listRef}
      onPointerEnter={activate}
      onPointerDown={trackPress}
      onFocus={activate}
    >
      {props.items.map(item => (
        <ReorderableItemContext key={item.id} value={INERT_REORDERABLE_ITEM}>
          <ReorderableListItemContainer>
            {props.children(item)}
          </ReorderableListItemContainer>
        </ReorderableItemContext>
      ))}
    </SecondaryNavigationList>
  );
}

interface SecondaryNavigationReorderableLinkProps extends Omit<
  SecondaryNavigationItemProps,
  'leadingItems' | 'onClick'
> {
  icon: ReactNode;
  onNavigate?: () => void;
}

function SecondaryNavigationReorderableLink({
  analyticsItemName,
  children,
  to,
  activeTo = to,
  isActive: incomingIsActive,
  end = false,
  icon,
  trailingItems,
  onNavigate,
}: SecondaryNavigationReorderableLinkProps) {
  const organization = useOrganization();
  const location = useLocation();
  const activeToList = Array.isArray(activeTo) ? activeTo : [activeTo];
  const isActive =
    incomingIsActive ??
    activeToList.some(path =>
      isPrimaryNavigationLinkActive(path, location.pathname, {end})
    );
  const {layout, features} = usePrimaryNavigation();
  const {reset: closeCollapsedNavigationHovercard} = useHovercardContext();
  const {setView} = useSecondaryNavigation();
  const preview = useSecondaryNavigationPreview();
  const getTrayAnalyticsParams = useNavigationTrayAnalyticsParams();
  const isMobile = layout === 'mobile';

  function handleClick(e: React.MouseEvent<HTMLAnchorElement>) {
    if (analyticsItemName) {
      trackAnalytics('navigation.secondary_item_clicked', {
        ...getTrayAnalyticsParams(),
        item: analyticsItemName,
        organization,
      });
    }
    // Let the browser handle modifier clicks so the view opens in a new tab/window.
    if (e.metaKey || e.ctrlKey || e.shiftKey) {
      return;
    }
    closeCollapsedNavigationHovercard();

    // On touch mobile devices, close the nav panel when navigating to a secondary item.
    // MobileNavigation watches for view === 'collapsed' and calls setIsOpen(false).
    if (isMobile && !features.hover) {
      setView('collapsed');
    }

    if (preview && isPreviewNavigationClick(e)) {
      preview.onNavigate();
    }
    onNavigate?.();
  }

  const sharedProps = {
    to,
    state: {source: SIDEBAR_NAVIGATION_SOURCE},
    layout,
    'aria-current': isActive ? ('page' as const) : undefined,
    onClick: handleClick,
  };

  const content = (
    <Fragment>
      <Flex
        justify="center"
        align="center"
        width={LEADING_SLOT_SIZE}
        height={LEADING_SLOT_SIZE}
        flexShrink={0}
        data-reorderable-handle-slot
      >
        {icon}
      </Flex>
      <Flex align="center" gap="xs" minWidth="0">
        <Container flex="1" minWidth="0">
          {children}
        </Container>
        {trailingItems}
      </Flex>
    </Fragment>
  );

  return (
    <Fragment>
      <SecondaryNavigationRow cursor="pointer">
        {gridProps => (
          <StyledReorderableLink {...mergeProps(sharedProps, gridProps)} layout="sidebar">
            {content}
          </StyledReorderableLink>
        )}
      </SecondaryNavigationRow>
      <GrabHandle />
    </Fragment>
  );
}

function GrabHandle() {
  const {attributes, isDragging, listeners, setActivatorNodeRef} =
    useReorderableItemContext();

  return (
    <Flex
      align="center"
      padding={`0 ${ITEM_PADDING_X}`}
      position="absolute"
      inset="0"
      pointerEvents="none"
    >
      <SecondaryNavigationLeadingSlot>
        <Flex width="18px" height="18px" justify="center" align="center">
          {flexProps => (
            <GrabHandleAnimation
              {...mergeProps(flexProps, listeners, attributes)}
              aria-label={t('Drag to reorder')}
              data-drag-icon
              ref={setActivatorNodeRef}
              style={{cursor: isDragging ? 'grabbing' : 'grab'}}
            >
              <IconGrabbable variant="muted" aria-hidden="true" />
            </GrabHandleAnimation>
          )}
        </Flex>
      </SecondaryNavigationLeadingSlot>
    </Flex>
  );
}

const GrabHandleAnimation = styled('div')`
  pointer-events: none;
  opacity: 0;
  z-index: 1;
  transition: opacity ${p => p.theme.motion.smooth.moderate};

  &:focus-visible {
    ${p => p.theme.focusRing()}
  }
`;

interface SecondaryNavigationFeatureBadgeProps {
  type: FeatureBadgeProps['type'];
}

/**
 * Feature badges can sit before the link label, so a tooltip on the right
 * would cover the label of the hovered link.
 */
function SecondaryNavigationFeatureBadge({type}: SecondaryNavigationFeatureBadgeProps) {
  return <FeatureBadge type={type} tooltipProps={{position: 'top'}} />;
}

interface SecondaryNavigationIndicatorProps {
  variant: 'accent' | 'danger' | 'warning';
  ref?: React.Ref<HTMLDivElement>;
}

function SecondaryNavigationIndicator(props: SecondaryNavigationIndicatorProps) {
  const {ref, variant, ...rest} = props;
  return (
    <Container
      position="absolute"
      top="0"
      right="0"
      width="10px"
      height="10px"
      radius="full"
      {...rest}
    >
      {p => <DotIndicator ref={ref} {...p} variant={variant} />}
    </Container>
  );
}

const DotIndicator = styled('div')<{variant: 'accent' | 'danger' | 'warning'}>`
  background: ${p => p.theme.tokens.graphics[p.variant].vibrant};
  border: 2px solid ${p => p.theme.tokens.border[p.variant].muted};
`;

const StyledReorderableLink = styled(Link, {
  shouldForwardProp: prop => prop !== 'layout',
})<{layout: 'mobile' | 'sidebar'}>`
  color: ${p => p.theme.tokens.interactive.link.neutral.rest};
  border: 0;
  user-select: none;

  /* Draw the border on an overlay so it doesn't shift the leading slot out of
   * line with section titles and the grab handle. */
  &::after {
    content: '';
    position: absolute;
    inset: 0;
    border: 1px solid transparent;
    border-radius: inherit;
    pointer-events: none;
  }

  &:focus-visible {
    ${p => p.theme.focusRing()}
  }

  &:hover {
    color: ${p => p.theme.tokens.interactive.link.neutral.hover};
    background-color: ${p =>
      p.theme.tokens.interactive.transparent.neutral.background.hover};

    &::after {
      border-color: ${p => p.theme.tokens.border.transparent.neutral.muted};
    }
  }

  &:active {
    color: ${p => p.theme.tokens.content.primary};
    background-color: ${p =>
      p.theme.tokens.interactive.transparent.accent.background.active};

    &::after {
      border-color: ${p => p.theme.tokens.interactive.transparent.accent.border};
    }
  }

  &[aria-current='page'] {
    background-color: ${p =>
      p.theme.tokens.interactive.transparent.accent.selected.background.rest};
    color: ${p => p.theme.tokens.content.primary};

    &::after {
      border-color: ${p => p.theme.tokens.border.transparent.accent.muted};
    }

    &:hover {
      background-color: ${p =>
        p.theme.tokens.interactive.transparent.accent.selected.background.hover};
    }
  }
`;

const SidebarNavigationLink = styled(Link)`
  color: ${p => p.theme.tokens.interactive.link.neutral.rest};
  border: 0;

  /* Draw the border on an overlay so it doesn't shift the leading slot out of
   * line with section titles and the grab handle. */
  &::after {
    content: '';
    position: absolute;
    inset: 0;
    border: 1px solid transparent;
    border-radius: inherit;
    pointer-events: none;
  }

  &:hover {
    color: ${p => p.theme.tokens.interactive.link.neutral.hover};
    background-color: ${p => p.theme.tokens.interactive.transparent.neutral.background.hover};

    &::after {
      border-color: ${p => p.theme.tokens.border.transparent.neutral.muted};
    }
  }

  &:active {
    color: ${p => p.theme.tokens.content.primary};
    background-color: ${p => p.theme.tokens.interactive.transparent.accent.background.active};

    &::after {
      border-color: ${p => p.theme.tokens.interactive.transparent.accent.border};
    }
  }

  &[aria-current='page'] {
    background-color: ${p => p.theme.tokens.interactive.transparent.accent.selected.background.rest};
    color: ${p => p.theme.tokens.content.primary};

    &::after {
      border-color: ${p => p.theme.tokens.border.transparent.accent.muted};
    }

    &:hover {
      background-color: ${p => p.theme.tokens.interactive.transparent.accent.selected.background.hover};
    }
  }
`;

export const SecondaryNavigation = {
  Preview: SecondaryNavigationPreviewContext,
  Header: SecondaryNavigationHeader,
  HeaderTitle: SecondaryNavigationHeaderTitle,
  Body: SecondaryNavigationBody,
  Section: SecondaryNavigationSection,
  Separator: SecondaryNavigationSeparator,
  List: SecondaryNavigationList,
  ListItem: SecondaryNavigationListItem,
  Link: SecondaryNavigationLink,
  ProjectIcon: SecondaryNavigationProjectIcon,
  Sidebar: SecondarySidebar,
  ReorderableList: SecondaryNavigationReorderableList,
  ReorderableLink: SecondaryNavigationReorderableLink,
  Indicator: SecondaryNavigationIndicator,
  FeatureBadge: SecondaryNavigationFeatureBadge,
};
