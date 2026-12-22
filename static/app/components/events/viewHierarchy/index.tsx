import {Fragment, useCallback, useMemo, useState} from 'react';
import styled from '@emotion/styled';

import {Container, Flex} from '@sentry/scraps/layout';

import {EmptyStateWarning} from 'sentry/components/emptyStateWarning';
import {trackAnalytics} from 'sentry/utils/analytics';
import {defined} from 'sentry/utils/defined';
import {useVirtualizedTree} from 'sentry/utils/profiling/hooks/useVirtualizedTree/useVirtualizedTree';
import type {VirtualizedTreeRenderedRow} from 'sentry/utils/profiling/hooks/useVirtualizedTree/virtualizedTreeUtils';
import {useOrganization} from 'sentry/utils/useOrganization';

import {DetailsPanel} from './detailsPanel';
import {Node} from './node';
import {RenderingSystem} from './renderingSystem';
import {Wireframe} from './wireframe';

function getNodeLabel({
  node,
  nodeField,
}: {
  node: ViewHierarchyWindow;
  nodeField: ViewHierarchyNodeField;
}) {
  const label = node[nodeField] ?? 'type';
  const {identifier} = node;
  return identifier ? `${label} - ${identifier}` : label;
}

function onScrollToNode(
  node: VirtualizedTreeRenderedRow<ViewHierarchyWindow> | undefined,
  scrollContainer: HTMLElement | HTMLElement[] | null,
  coordinates: {depth: number; top: number} | undefined
) {
  if (node) {
    // When a user keyboard navigates to a node that's rendered in the "overscroll"
    const lastCell = node.ref?.lastChild as HTMLElement | null | undefined;
    if (lastCell) {
      lastCell.scrollIntoView({block: 'nearest', inline: 'nearest'});
    }
  } else if (coordinates) {
    // When a user clicks on a wireframe node that's not rendered in the "overscroll"
    // we need to scroll to where the node would be rendered
    const left = coordinates.depth * 16;
    if (Array.isArray(scrollContainer)) {
      scrollContainer.forEach(container => {
        container.scrollBy({left});
      });
    } else if (scrollContainer) {
      scrollContainer.scrollBy({left});
    }
  }
}

// there can be many other properties, but we only care about a few
export type ViewHierarchyWindow = {
  alpha?: number;
  children?: ViewHierarchyWindow[];
  depth?: number;
  height?: number;
  identifier?: string;
  name?: string;
  type?: string;
  visible?: boolean;
  width?: number;
  x?: number;
  y?: number;
};

export type ViewHierarchyData = {
  rendering_system: string;
  positioning?: 'absolute' | 'relative';
  windows?: ViewHierarchyWindow[];
};

export type ViewHierarchyNodeField = 'type' | 'name';

type ViewHierarchyProps = {
  emptyMessage: string;
  nodeField: ViewHierarchyNodeField;
  showWireframe: boolean;
  viewHierarchy: ViewHierarchyData | null;
  platform?: string;
};

export function ViewHierarchy({
  viewHierarchy,
  emptyMessage,
  showWireframe,
  platform,
  nodeField,
}: ViewHierarchyProps) {
  const organization = useOrganization();
  const [scrollContainerRef, setScrollContainerRef] = useState<HTMLDivElement | null>(
    null
  );
  const [selectedNode, setSelectedNode] = useState(viewHierarchy?.windows?.[0]);
  const [userHasSelected, setUserHasSelected] = useState(false);
  const hierarchy = useMemo(() => {
    return viewHierarchy?.windows ?? [];
  }, [viewHierarchy?.windows]);

  const {
    items,
    selectedNodeIndex,
    containerStyles,
    scrollContainerStyles,
    hoveredGhostRowRef,
    clickedGhostRowRef,
    handleExpandTreeNode,
    handleRowClick,
    handleRowKeyDown,
    handleRowMouseEnter,
    handleScrollTo,
  } = useVirtualizedTree({
    rowHeight: 20,
    scrollContainer: scrollContainerRef,
    tree: hierarchy,
    expanded: true,
    overscroll: 10,
    initialSelectedNodeIndex: 0,
    onScrollToNode,
  });

  // The tree can select a row without its onClick firing, like with the keyboard or a click in the
  // space beside it, so follow the tree's selection.
  const selectedRow = items.find(row => row.key === selectedNodeIndex);
  if (selectedRow && selectedRow.item.node !== selectedNode) {
    setSelectedNode(selectedRow.item.node);
    setUserHasSelected(true);
  }

  // Scroll to the selected node when it changes
  const onWireframeNodeSelect = useCallback(
    (node?: ViewHierarchyWindow) => {
      setUserHasSelected(true);
      setSelectedNode(node);
      handleScrollTo(item => item === node);
      trackAnalytics('issue_details.view_hierarchy.select_from_wireframe', {
        organization,
        platform,
        user_org_role: organization.orgRole,
      });
    },
    [handleScrollTo, organization, platform]
  );

  if (!hierarchy.length) {
    return (
      <EmptyStateContainer>
        <EmptyStateWarning small>{emptyMessage}</EmptyStateWarning>
      </EmptyStateContainer>
    );
  }

  const viewHierarchyContent = (
    <Fragment>
      <RenderingSystem platform={platform} system={viewHierarchy?.rendering_system} />
      <Flex gap="md" height="700px">
        <Left hasRight={showWireframe}>
          <TreeContainer>
            <div ref={hoveredGhostRowRef} />
            <div ref={clickedGhostRowRef} />
            <Container
              padding="0 lg lg lg"
              ref={setScrollContainerRef}
              style={scrollContainerStyles}
            >
              <Container position="relative" style={containerStyles}>
                {items.map(row => {
                  const key = `view-hierarchy-node-${row.key}`;
                  const isSelected = row.key === selectedNodeIndex;
                  const onRowClick = handleRowClick(row.key);

                  return (
                    <TreeItem
                      key={key}
                      ref={element => {
                        row.ref = element;
                      }}
                      style={row.styles}
                      tabIndex={isSelected ? 0 : 1}
                      onMouseEnter={handleRowMouseEnter(row.key)}
                      onKeyDown={handleRowKeyDown}
                      onClick={event => {
                        onRowClick(event);
                        trackAnalytics('issue_details.view_hierarchy.select_from_tree', {
                          organization,
                          platform,
                          user_org_role: organization.orgRole,
                        });
                      }}
                    >
                      {row.item.depth !== 0 && <DepthMarker depth={row.item.depth} />}
                      <Node
                        id={key}
                        label={getNodeLabel({node: row.item.node, nodeField})}
                        onExpandClick={() =>
                          handleExpandTreeNode(row.item, !row.item.expanded, {
                            expandChildren: false,
                          })
                        }
                        collapsible={!!row.item.node.children?.length}
                        isExpanded={row.item.expanded}
                        isFocused={isSelected}
                      />
                    </TreeItem>
                  );
                })}
              </Container>
            </Container>
          </TreeContainer>
          {defined(selectedNode) && (
            <DetailsContainer>
              <DetailsPanel
                data={selectedNode}
                getTitle={node => getNodeLabel({node, nodeField})}
              />
            </DetailsContainer>
          )}
        </Left>
        {showWireframe && (
          <Right>
            <Wireframe
              hierarchy={hierarchy}
              selectedNode={userHasSelected ? selectedNode : undefined}
              onNodeSelect={onWireframeNodeSelect}
              platform={platform}
              positioning={viewHierarchy?.positioning}
            />
          </Right>
        )}
      </Flex>
    </Fragment>
  );

  return (
    <Container marginLeft="xl" position="relative">
      {viewHierarchyContent}
    </Container>
  );
}

const Left = styled('div')<{hasRight?: boolean}>`
  width: ${p => (p.hasRight ? '40%' : '100%')};
  display: flex;
  gap: ${p => p.theme.space.md};
  flex-direction: column;
`;

const Right = styled('div')`
  width: 60%;
  border: 1px solid ${p => p.theme.colors.gray100};
  border-radius: ${p => p.theme.radius.md};
  overflow: hidden;
`;

const TreeContainer = styled('div')`
  position: relative;
  height: 70%;
  overflow: hidden;
  background-color: ${p => p.theme.tokens.background.primary};
  border: 1px solid ${p => p.theme.colors.gray100};
  border-radius: ${p => p.theme.radius.md};
  border-top-left-radius: 0;
`;

const DetailsContainer = styled('div')`
  max-height: 30%;
  border: 1px solid ${p => p.theme.colors.gray100};
  border-radius: ${p => p.theme.radius.md};
  overflow: auto;
`;

const TreeItem = styled('div')`
  display: flex;
  height: 20px;
  width: 100%;

  :focus {
    outline: none;
  }
`;

// Draw a 1px wide gray marker every 15px
const DepthMarker = styled('div')<{depth: number}>`
  padding-left: calc(${p => p.theme.space.xl} * ${p => p.depth});

  background-image: repeating-linear-gradient(
    90deg,
    ${p => p.theme.colors.gray200} 5px,
    ${p => p.theme.colors.gray200} 6px,
    transparent 6px,
    transparent 21px
  );
`;

const EmptyStateContainer = styled('div')`
  border: 1px solid ${p => p.theme.colors.gray100};
  border-radius: ${p => p.theme.radius.md};
`;
