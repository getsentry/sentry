import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useReducer,
  useRef,
  useState,
} from 'react';
import {useTheme} from '@emotion/react';

import {useEffectAfterFirstRender} from 'sentry/utils/useEffectAfterFirstRender';

import {VirtualizedTreeReducer} from './useVirtualizedTreeReducer';
import {VirtualizedTree} from './VirtualizedTree';
import type {VirtualizedTreeNode} from './VirtualizedTreeNode';
import type {VirtualizedTreeRenderedRow} from './virtualizedTreeUtils';
import {
  cancelAnimationTimeout,
  computeVirtualizedTreeNodeScrollTop,
  findCarryOverIndex,
  findRenderedItems,
  markRowAsClicked,
  markRowAsHovered,
  requestAnimationTimeout,
} from './virtualizedTreeUtils';

type MaybeContainers = HTMLElement | HTMLElement[] | null;
function getMaxScrollHeight(containers: MaybeContainers) {
  if (!containers) {
    return 0;
  }
  if (!Array.isArray(containers)) {
    return containers.getBoundingClientRect()?.height ?? 0;
  }
  return Math.max(
    ...containers.map(container => container.getBoundingClientRect().height)
  );
}

function getMinScrollTop(containers: MaybeContainers) {
  if (!containers) {
    return 0;
  }
  if (!Array.isArray(containers)) {
    return containers.scrollTop;
  }
  return Math.min(...containers.map(container => container.scrollTop));
}

function scrollToTop(top: number, containers: MaybeContainers) {
  if (!containers) {
    return;
  }
  if (!Array.isArray(containers)) {
    containers.scrollTop = top;
    return;
  }
  containers.forEach(container => {
    container.scrollTop = top;
  });
}

// Rows in a table scroll container start below its border and header, not at its top.
function getRowIndexAtClientY(
  container: HTMLElement,
  clientY: number,
  scrollTop: number,
  rowHeight: number
) {
  const rowsTop =
    container instanceof HTMLTableElement
      ? container.clientTop + (container.tHead?.offsetHeight ?? 0)
      : 0;
  return Math.floor(
    (scrollTop + clientY - container.getBoundingClientRect().top - rowsTop) / rowHeight
  );
}

function addListenerToContainer(
  container: MaybeContainers,
  type: string,
  listener: (evt: any) => void,
  options?: AddEventListenerOptions & EventListenerOptions
) {
  if (!container) {
    return;
  }
  if (Array.isArray(container)) {
    container.forEach(c => c.addEventListener(type, listener, options));
    return;
  }
  container.addEventListener(type, listener, options);
}

function removeListenerFromContainer(
  container: MaybeContainers,
  type: string,
  listener: (evt: any) => void,
  options?: AddEventListenerOptions & EventListenerOptions
) {
  if (!container) {
    return;
  }
  if (Array.isArray(container)) {
    container.forEach(c => c.removeEventListener(type, listener, options));
    return;
  }
  container.removeEventListener(type, listener, options);
}

export interface TreeLike {
  children?: TreeLike[];
}

const DEFAULT_OVERSCROLL_ITEMS = 5;

export interface UseVirtualizedTreeProps<T extends TreeLike> {
  rowHeight: number;
  scrollContainer: MaybeContainers;
  tree: T[];
  expanded?: boolean;
  initialSelectedNodeIndex?: number;
  onScrollToNode?: (
    node: VirtualizedTreeRenderedRow<T> | undefined,
    scrollContainer: MaybeContainers,
    coordinates?: {depth: number; top: number}
  ) => void;
  overscroll?: number;
  skipFunction?: (node: VirtualizedTreeNode<T>) => boolean;
  sortFunction?: (a: VirtualizedTreeNode<T>, b: VirtualizedTreeNode<T>) => number;
  virtualizedTree?: VirtualizedTree<T>;
}

export function useVirtualizedTree<T extends TreeLike>(
  props: UseVirtualizedTreeProps<T>
) {
  const onScrollToNode = props.onScrollToNode;
  const theme = useTheme();
  const clickedGhostRowRef = useRef<HTMLDivElement | null>(null);
  const hoveredGhostRowRef = useRef<HTMLDivElement | null>(null);
  const pendingScrollRef = useRef<{
    depth: number;
    index: number;
    scrollTop: number;
  } | null>(null);
  const pendingFocusIndexRef = useRef<number | null>(null);

  const [state, dispatch] = useReducer(VirtualizedTreeReducer, {
    scrollTop: 0,
    roots: props.tree,
    selectedNodeIndex: props.initialSelectedNodeIndex ?? null,
    overscroll: props.overscroll ?? DEFAULT_OVERSCROLL_ITEMS,
    scrollHeight: getMaxScrollHeight(props.scrollContainer),
  });

  const [tree, setTree] = useState(() => {
    const initialTree =
      props.virtualizedTree ||
      VirtualizedTree.fromRoots(props.tree, props.expanded, props.skipFunction);

    if (props.sortFunction) {
      initialTree.sort(props.sortFunction);
    }

    return initialTree;
  });

  const items = useMemo(
    () =>
      findRenderedItems<T>({
        items: tree.flattened,
        scrollHeight: state.scrollHeight,
        scrollTop: state.scrollTop,
        overscroll: state.overscroll,
        rowHeight: props.rowHeight,
      }),
    [
      state.scrollHeight,
      state.scrollTop,
      state.overscroll,
      tree.flattened,
      props.rowHeight,
    ]
  );

  const flattenedHistory = useRef<ReadonlyArray<VirtualizedTreeNode<T>>>(tree.flattened);
  const expandedHistory = useRef(new Set<T>());

  // Keep refs to the latest values so that event handlers can read them without re-rendering
  const latestStateRef = useRef(state);
  const latestTreeRef = useRef(tree);
  const latestItemsRef = useRef(items);
  useLayoutEffect(() => {
    latestStateRef.current = state;
    latestTreeRef.current = tree;
    latestItemsRef.current = items;
    flattenedHistory.current = tree.flattened;
  }, [state, tree, items]);

  // Keyboard navigation needs the selected row to have focus. A row outside of the
  // rendered range gets it once it's scrolled into view.
  const focusRow = useCallback((index: number) => {
    const element = latestItemsRef.current.find(item => item.key === index)?.ref;
    pendingFocusIndexRef.current = element ? null : index;
    element?.focus({preventScroll: true});
  }, []);

  useLayoutEffect(() => {
    if (pendingFocusIndexRef.current === null) {
      return;
    }

    // Another row was selected before this one was rendered
    if (pendingFocusIndexRef.current !== state.selectedNodeIndex) {
      pendingFocusIndexRef.current = null;
      return;
    }

    const element = items.find(item => item.key === state.selectedNodeIndex)?.ref;
    if (!element) {
      return;
    }

    pendingFocusIndexRef.current = null;

    // The browser moves focus to the body when the focused row is scrolled out of the rendered
    // range. If it's on anything else outside of the tree, the user moved it there.
    const isFocusAvailable =
      document.activeElement === document.body ||
      [props.scrollContainer]
        .flat()
        .some(container => container?.contains(document.activeElement));
    if (isFocusAvailable) {
      element.focus({preventScroll: true});
    }
  }, [items, state.selectedNodeIndex, props.scrollContainer]);

  useEffect(() => {
    markRowAsClicked(state.selectedNodeIndex, items, {
      ghostRowRef: clickedGhostRowRef.current,
      rowHeight: props.rowHeight,
      scrollTop: state.scrollTop,
      theme,
    });
  }, [items, props.rowHeight, state.scrollTop, state.selectedNodeIndex, theme]);

  // On scroll, we update scrollTop position.
  // Keep a rafId reference in the unlikely event where component unmounts before raf is executed.
  const scrollEndTimeoutId = useRef<
    ReturnType<typeof requestAnimationTimeout> | undefined
  >(undefined);

  useEffectAfterFirstRender(() => {
    const newTree =
      props.virtualizedTree ||
      VirtualizedTree.fromRoots(
        props.tree,
        props.expanded,
        props.skipFunction,
        expandedHistory.current
      );

    if (props.sortFunction) {
      newTree.sort(props.sortFunction);
    }

    const selectedNodeIndex = findCarryOverIndex(
      typeof latestStateRef.current.selectedNodeIndex === 'number'
        ? flattenedHistory.current[latestStateRef.current.selectedNodeIndex]
        : null,
      newTree
    );

    const scroll = getMinScrollTop(props.scrollContainer);
    scrollToTop(scroll, props.scrollContainer);

    dispatch({type: 'set selected node index', payload: selectedNodeIndex});
    setTree(newTree);

    markRowAsClicked(selectedNodeIndex, latestItemsRef.current, {
      ghostRowRef: clickedGhostRowRef.current,
      rowHeight: props.rowHeight,
      scrollTop: scroll,
      theme,
    });

    markRowAsHovered(null, latestItemsRef.current, {
      ghostRowRef: hoveredGhostRowRef.current,
      rowHeight: props.rowHeight,
      scrollTop: scroll,
      theme,
    });

    expandedHistory.current = newTree.getAllExpandedNodes(expandedHistory.current);
  }, [
    props.tree,
    props.virtualizedTree,
    props.expanded,
    props.skipFunction,
    props.sortFunction,
    props.rowHeight,
    props.scrollContainer,
    theme,
  ]);

  useEffect(() => {
    const scrollContainer = props.scrollContainer;

    if (!scrollContainer) {
      return;
    }

    let raf: number;
    function handleScroll(evt: any) {
      if (!props.scrollContainer) {
        return;
      }
      const scrollTop = Math.max(0, evt.target.scrollTop);
      if (raf !== undefined) {
        window.cancelAnimationFrame(raf);
      }

      raf = window.requestAnimationFrame(() => {
        dispatch({type: 'set scroll top', payload: scrollTop});
        if (Array.isArray(props.scrollContainer)) {
          for (const element of props.scrollContainer) {
            if (element === evt.target) {
              // our scroll event is non blocking, so we only need to update the other containers
              continue;
            }
            element.scrollTop = scrollTop;
          }
        }
        if (Array.isArray(props.scrollContainer)) {
          props.scrollContainer.forEach(container => {
            if (!container.firstChild) {
              return;
            }
            (container.firstChild as HTMLElement).style.pointerEvents = 'none';
          });
        } else if (props.scrollContainer?.firstChild) {
          (props.scrollContainer.firstChild as HTMLElement).style.pointerEvents = 'none';
        }
      });

      if (scrollEndTimeoutId.current !== undefined) {
        cancelAnimationTimeout(scrollEndTimeoutId.current);
      }

      scrollEndTimeoutId.current = requestAnimationTimeout(() => {
        if (!props.scrollContainer) {
          return;
        }
        if (Array.isArray(props.scrollContainer)) {
          props.scrollContainer.forEach(container => {
            if (!container.firstChild) {
              return;
            }
            (container.firstChild as HTMLElement).style.pointerEvents = 'auto';
          });
        } else {
          (props.scrollContainer.firstChild as HTMLElement).style.pointerEvents = 'auto';
        }
      }, 150);

      if (latestStateRef.current.selectedNodeIndex !== null) {
        markRowAsClicked(
          latestStateRef.current.selectedNodeIndex,
          latestItemsRef.current,
          {
            ghostRowRef: clickedGhostRowRef.current,
            rowHeight: props.rowHeight,
            scrollTop,
            theme,
          }
        );
      }

      markRowAsHovered(null, latestItemsRef.current, {
        ghostRowRef: hoveredGhostRowRef.current,
        rowHeight: props.rowHeight,
        scrollTop: latestStateRef.current.scrollTop,
        theme,
      });
    }

    const scrollListenerOptions: AddEventListenerOptions & EventListenerOptions = {
      passive: true,
    };

    if (Array.isArray(props.scrollContainer)) {
      props.scrollContainer.forEach(container => {
        container.addEventListener('scroll', handleScroll, scrollListenerOptions);
      });
    } else if (scrollContainer) {
      (scrollContainer as HTMLElement).addEventListener(
        'scroll',
        handleScroll,
        scrollListenerOptions
      );
    }

    return () => {
      if (raf !== undefined) {
        window.cancelAnimationFrame(raf);
      }
      if (!scrollContainer) {
        return;
      }
      if (Array.isArray(props.scrollContainer)) {
        props.scrollContainer.forEach(container => {
          container.removeEventListener('scroll', handleScroll, scrollListenerOptions);
        });
      } else {
        (scrollContainer as HTMLElement).removeEventListener(
          'scroll',
          handleScroll,
          scrollListenerOptions
        );
      }
    };
  }, [props.scrollContainer, props.rowHeight, theme]);

  useEffect(() => {
    const scrollContainer = props.scrollContainer;

    if (!scrollContainer) {
      return;
    }

    // Because nodes dont span the full width, it's possible for users to
    // click or hover on a node at the far right end which is outside of the row width.
    // In that case, we check if the cursor position overlaps with a row and select that row.
    const handleClick = (evt: MouseEvent) => {
      if (evt.target !== scrollContainer) {
        // user clicked on an element inside the container, defer to onClick
        return;
      }

      const index = getRowIndexAtClientY(
        evt.target as HTMLElement,
        evt.clientY,
        latestStateRef.current.scrollTop,
        props.rowHeight
      );

      // If a node exists at the index, select it
      if (latestTreeRef.current.flattened[index]) {
        dispatch({type: 'set selected node index', payload: index});
        markRowAsClicked(index, latestItemsRef.current, {
          ghostRowRef: clickedGhostRowRef.current,
          rowHeight: props.rowHeight,
          scrollTop: latestStateRef.current.scrollTop,
          theme,
        });
        focusRow(index);
      }
    };

    // Because nodes dont span the full width, it's possible for users to
    // click on a node at the far right end which is outside of the row width.
    // In that case, check if the top position where the user clicked overlaps
    // with a row and select that row.
    const handleMouseMove = (evt: MouseEvent) => {
      if (evt.target !== scrollContainer) {
        // user clicked on an element inside the container, defer to onClick
        return;
      }

      const index = getRowIndexAtClientY(
        evt.target as HTMLElement,
        evt.clientY,
        latestStateRef.current.scrollTop,
        props.rowHeight
      );

      const element = latestItemsRef.current.find(item => item.key === index);
      if (element?.ref) {
        element.ref.dataset.hovered = 'true';
        markRowAsHovered(index, latestItemsRef.current, {
          ghostRowRef: hoveredGhostRowRef.current,
          rowHeight: props.rowHeight,
          scrollTop: latestStateRef.current.scrollTop,
          theme,
        });
      }
    };

    addListenerToContainer(scrollContainer, 'click', handleClick);
    addListenerToContainer(scrollContainer, 'mousemove', handleMouseMove);

    return () => {
      removeListenerFromContainer(scrollContainer, 'click', handleClick);
      removeListenerFromContainer(scrollContainer, 'mousemove', handleMouseMove);
    };
  }, [focusRow, props.rowHeight, props.scrollContainer, theme]);

  // When mouseleave is triggered on the contianer,
  // we need to hide the ghost row to avoid an orphaned row
  useEffect(() => {
    const container = props.scrollContainer;
    if (!container) {
      return;
    }

    function onMouseLeave() {
      markRowAsHovered(null, latestItemsRef.current, {
        ghostRowRef: hoveredGhostRowRef.current,
        rowHeight: props.rowHeight,
        scrollTop: latestStateRef.current.scrollTop,
        theme,
      });
    }

    const options = {passive: true};
    addListenerToContainer(container, 'mouseleave', onMouseLeave, options);

    return () => {
      removeListenerFromContainer(container, 'mouseleave', onMouseLeave, options);
    };
  }, [props.scrollContainer, theme, props.rowHeight]);

  // When a row is hovered, we update the ghost row
  const handleRowMouseEnter = useCallback(
    (key: number) => {
      return (_evt: React.MouseEvent<HTMLElement>) => {
        markRowAsHovered(key, latestItemsRef.current, {
          ghostRowRef: hoveredGhostRowRef.current,
          rowHeight: props.rowHeight,
          scrollTop: latestStateRef.current.scrollTop,
          theme,
        });
      };
    },
    [theme, props.rowHeight]
  );

  // When a row is clicked, we update the selected node
  const handleRowClick = useCallback(
    (selectedNodeIndex: number) => {
      return (_evt: React.MouseEvent<HTMLElement>) => {
        dispatch({type: 'set selected node index', payload: selectedNodeIndex});
        markRowAsClicked(selectedNodeIndex, latestItemsRef.current, {
          ghostRowRef: clickedGhostRowRef.current,
          rowHeight: props.rowHeight,
          scrollTop: latestStateRef.current.scrollTop,
          theme,
        });
      };
    },
    [props.rowHeight, theme]
  );

  // When a node is expanded, the underlying tree is recomputed (the flattened tree is updated)
  // We copy the properties of the old tree by creating a new instance of VirtualizedTree
  // and passing in the roots and its flattened representation so that no extra work is done.
  const handleExpandTreeNode = useCallback(
    (node: VirtualizedTreeNode<T>, expand: boolean, opts?: {expandChildren: boolean}) => {
      // When we expand nodes, tree.expand will mutate the underlying tree which then
      // gets copied to the new tree instance. To get the right index, we need to read
      // it before any mutations are made
      const previousNode =
        latestStateRef.current.selectedNodeIndex === null
          ? null
          : (latestTreeRef.current.flattened[latestStateRef.current.selectedNodeIndex] ??
            null);

      latestTreeRef.current.expandNode(node, expand, opts);
      const newTree = new VirtualizedTree(
        latestTreeRef.current.roots,
        latestTreeRef.current.flattened
      );
      expandedHistory.current = newTree.getAllExpandedNodes(new Set());

      // Hide or update the ghost if necessary
      const selectedNodeIndex = findCarryOverIndex(previousNode, newTree);

      dispatch({type: 'set selected node index', payload: selectedNodeIndex});
      setTree(newTree);

      markRowAsClicked(selectedNodeIndex, latestItemsRef.current, {
        ghostRowRef: clickedGhostRowRef.current,
        rowHeight: props.rowHeight,
        scrollTop: latestStateRef.current.scrollTop,
        theme,
      });
    },
    [props.rowHeight, theme]
  );

  // When a tree is sorted, we sort all of the nodes in the tree and not just the visible ones
  // We could probably optimize this to lazily sort as we scroll, but since we want the least amount
  // of work during scrolling, we just sort the entire tree every time.
  const handleSortingChange = useCallback(
    (sortFn: (a: VirtualizedTreeNode<T>, b: VirtualizedTreeNode<T>) => number) => {
      // When we sort nodes, tree.sort will mutate the underlying tree which then
      // gets copied to the new tree instance. To get the right index, we need to read
      // it before any mutations are made
      const previousNode =
        latestStateRef.current.selectedNodeIndex === null
          ? null
          : (latestTreeRef.current.flattened[latestStateRef.current.selectedNodeIndex] ??
            null);

      latestTreeRef.current.sort(sortFn);
      const newTree = new VirtualizedTree(
        latestTreeRef.current.roots,
        latestTreeRef.current.flattened
      );

      // Hide or update the ghost if necessary
      const selectedNodeIndex = findCarryOverIndex(previousNode, newTree);

      dispatch({type: 'set selected node index', payload: selectedNodeIndex});
      setTree(newTree);
    },
    []
  );

  // Keyboard navigation for row
  const handleRowKeyDown = useCallback(
    (event: React.KeyboardEvent) => {
      if (latestStateRef.current.selectedNodeIndex === null) {
        return;
      }

      // Cant move anywhere if there are no nodes
      if (!latestTreeRef.current.flattened.length) {
        return;
      }

      if (event.key === 'Enter') {
        handleExpandTreeNode(
          latestTreeRef.current.flattened[latestStateRef.current.selectedNodeIndex]!,
          !latestTreeRef.current.flattened[latestStateRef.current.selectedNodeIndex]!
            .expanded,
          {expandChildren: event.metaKey || event.ctrlKey}
        );
      }

      if (event.key === 'ArrowRight' || event.key === 'ArrowLeft') {
        handleExpandTreeNode(
          latestTreeRef.current.flattened[latestStateRef.current.selectedNodeIndex]!,
          event.key === 'ArrowLeft' ? false : true,
          {expandChildren: event.metaKey || event.ctrlKey}
        );
      }

      if (event.key === 'ArrowDown') {
        event.preventDefault();

        if (event.metaKey || event.ctrlKey) {
          const index = latestTreeRef.current.flattened.length - 1;

          dispatch({type: 'set selected node index', payload: index});
          markRowAsClicked(index, latestItemsRef.current, {
            ghostRowRef: clickedGhostRowRef.current,
            rowHeight: props.rowHeight,
            scrollTop: latestStateRef.current.scrollTop,
            theme,
          });
          focusRow(index);
          return;
        }

        // This is fine because we are only searching visible items
        // and not the entire tree of nodes
        const indexInVisibleItems = latestItemsRef.current.findIndex(
          i => i.key === latestStateRef.current.selectedNodeIndex
        );

        if (indexInVisibleItems !== -1) {
          const nextIndex = indexInVisibleItems + 1;

          // Bounds check if we are at end of list
          if (
            latestStateRef.current.selectedNodeIndex ===
            latestTreeRef.current.flattened.length - 1
          ) {
            return;
          }

          dispatch({
            type: 'set selected node index',
            payload: latestItemsRef.current[nextIndex]!.key,
          });

          const node = latestItemsRef.current[nextIndex];
          if (!node) {
            throw new RangeError('Tree nextIndex is out of range of rendered items');
          }
          focusRow(node.key);
          if (onScrollToNode) {
            onScrollToNode(node, props.scrollContainer);
          } else {
            node.ref?.scrollIntoView({block: 'nearest'});
          }

          markRowAsClicked(
            latestItemsRef.current[nextIndex]!.key,
            latestItemsRef.current,
            {
              ghostRowRef: clickedGhostRowRef.current,
              rowHeight: props.rowHeight,
              scrollTop: latestStateRef.current.scrollTop,
              theme,
            }
          );
        }
      }

      if (event.key === 'ArrowUp') {
        event.preventDefault();

        if (event.metaKey || event.ctrlKey) {
          dispatch({type: 'set selected node index', payload: 0});
          markRowAsClicked(0, latestItemsRef.current, {
            ghostRowRef: clickedGhostRowRef.current,
            rowHeight: props.rowHeight,
            scrollTop: latestStateRef.current.scrollTop,
            theme,
          });
          focusRow(0);
          return;
        }

        // This is fine because we are only searching visible items
        // and not the entire tree of nodes
        const indexInVisibleItems = latestItemsRef.current.findIndex(
          i => i.key === latestStateRef.current.selectedNodeIndex
        );

        if (indexInVisibleItems !== -1) {
          const nextIndex = indexInVisibleItems - 1;

          // Bound check if we are at start of list
          if (nextIndex < 0) {
            return;
          }

          dispatch({
            type: 'set selected node index',
            payload: latestItemsRef.current[nextIndex]!.key,
          });
          markRowAsClicked(
            latestItemsRef.current[nextIndex]!.key,
            latestItemsRef.current,
            {
              ghostRowRef: clickedGhostRowRef.current,
              rowHeight: props.rowHeight,
              scrollTop: latestStateRef.current.scrollTop,
              theme,
            }
          );
          const node = latestItemsRef.current[nextIndex];
          if (!node) {
            throw new RangeError('Tree nextIndex is out of range of rendered items');
          }
          focusRow(node.key);
          if (onScrollToNode) {
            onScrollToNode(node, props.scrollContainer);
          } else {
            node.ref?.scrollIntoView({block: 'nearest'});
          }
        }
      }
    },
    [
      focusRow,
      handleExpandTreeNode,
      props.rowHeight,
      props.scrollContainer,
      onScrollToNode,
      theme,
    ]
  );

  const handleScrollTo = useCallback(
    (matcher: (item: T) => boolean) => {
      if (!props.scrollContainer) {
        return;
      }
      const node = latestTreeRef.current.findNode(matcher);
      // If we cant find, noop
      if (!node) {
        return;
      }

      // It is a bit unfortunate, but expandNode assumes a parent->child relationship
      // meaning a child node cannot expand its parent. This means that after we find our leaf node,
      // we need to call expand nodes in reverse path to our node, so we need to find the path
      // to our leaf node first, then expand each node in reverse order. This is a bit inefficient, but
      // it enables us to make constant space updates to the tree and avoid doing an O(n) lookup
      // for all node children when they are expanded. Since stack size is capped, this should never
      // exceed a couple hundred iterations and **should** be a reasonable tradeoff in performance.
      const edges: Array<VirtualizedTreeNode<T>> = [];
      let path = node.parent;

      while (path && !path.expanded) {
        edges.push(path);
        path = path.parent;
      }

      while (edges.length) {
        const next = edges.pop();
        if (next) {
          latestTreeRef.current.expandNode(next, true);
        }
      }

      const newTree = new VirtualizedTree(
        latestTreeRef.current.roots,
        latestTreeRef.current.flattened
      );
      expandedHistory.current = newTree.getAllExpandedNodes(expandedHistory.current);
      const newlyVisibleIndex = newTree.flattened.findIndex(n => matcher(n.node));

      if (newlyVisibleIndex === -1) {
        return;
      }
      const newScrollTop = computeVirtualizedTreeNodeScrollTop(
        {
          index: newlyVisibleIndex,
          rowHeight: props.rowHeight,
          scrollHeight: latestStateRef.current.scrollHeight,
          currentScrollTop: latestStateRef.current.scrollTop,
          maxScrollableHeight: newTree.flattened.length * props.rowHeight,
        },
        'center'
      );

      setTree(newTree);
      dispatch({
        type: 'scroll to index',
        payload: {selectedNodeIndex: newlyVisibleIndex, scrollTop: newScrollTop},
      });

      markRowAsClicked(newlyVisibleIndex, latestItemsRef.current, {
        ghostRowRef: clickedGhostRowRef.current,
        rowHeight: props.rowHeight,
        scrollTop: newScrollTop,
        theme,
      });

      // A view larger than the previous one has to render before it can be
      // scrolled to its new position, or the scroll is clamped to the previous
      // scroll height, so the scroll waits for the next commit.
      pendingScrollRef.current = {
        depth: node.depth,
        index: newlyVisibleIndex,
        scrollTop: newScrollTop,
      };
    },

    [props.rowHeight, props.scrollContainer, theme]
  );

  useLayoutEffect(() => {
    const pendingScroll = pendingScrollRef.current;
    if (!pendingScroll || !props.scrollContainer) {
      return;
    }

    pendingScrollRef.current = null;

    if (Array.isArray(props.scrollContainer)) {
      props.scrollContainer.forEach(container => {
        container.scrollTo({top: pendingScroll.scrollTop});
      });
    } else {
      props.scrollContainer.scrollTo({top: pendingScroll.scrollTop});
    }

    onScrollToNode?.(
      latestItemsRef.current.find(item => item.key === pendingScroll.index),
      props.scrollContainer,
      {top: pendingScroll.scrollTop, depth: pendingScroll.depth}
    );
  });

  // Basic required styles for the scroll container
  const scrollContainerStyles: React.CSSProperties = useMemo(() => {
    return {
      height: '100%',
      overflow: 'auto',
      position: 'relative',
      willChange: 'transform',
    };
  }, []);

  // Basic styles for the element container. We fake the height so that the
  // scrollbar is sized according to the number of items in the list.
  const containerStyles: React.CSSProperties = useMemo(() => {
    const height = tree.flattened.length * props.rowHeight;
    return {height, maxHeight: height};
  }, [tree.flattened.length, props.rowHeight]);

  // Register a resize observer for when the scroll container is resized.
  // When the container is resized, update the scroll height in our state.
  // Similarly to handleScroll, we use requestAnimationFrame to avoid overupdating the UI
  useEffect(() => {
    if (!props.scrollContainer) {
      return;
    }
    let rafId: number | undefined;
    const resizeObserver = new window.ResizeObserver(elements => {
      rafId = window.requestAnimationFrame(() => {
        // We only care about changes to the height of the scroll container,
        // if it has not changed then do not update the scroll height.
        if (elements[0]?.contentRect?.height !== latestStateRef.current.scrollHeight) {
          dispatch({
            type: 'set scroll height',
            payload: elements[0]?.contentRect?.height ?? 0,
          });
        }
      });
    });

    if (Array.isArray(props.scrollContainer)) {
      props.scrollContainer.forEach(container => {
        resizeObserver.observe(container);
      });
    } else {
      resizeObserver.observe(props.scrollContainer);
    }

    return () => {
      if (typeof rafId === 'number') {
        window.cancelAnimationFrame(rafId);
      }
      resizeObserver.disconnect();
    };
  }, [props.scrollContainer]);

  const getNodeAtIndex = useCallback((index: number) => {
    return latestItemsRef.current.find(row => row.key === index)?.item?.node;
  }, []);

  return {
    tree,
    items,
    selectedNodeIndex: state.selectedNodeIndex,
    dispatch,
    handleScrollTo,
    handleRowClick,
    handleRowKeyDown,
    handleRowMouseEnter,
    handleExpandTreeNode,
    handleSortingChange,
    scrollContainerStyles,
    containerStyles,
    clickedGhostRowRef,
    hoveredGhostRowRef,
    getNodeAtIndex,
  };
}
