import {useCallback, useContext, useEffect, useRef} from 'react';

import {
  getContextChipNodeData,
  getContextChipNodeId,
  type ContextChip,
} from 'sentry/views/seerExplorer/contextChips';
import {
  LLMNodeContext,
  useLLMContextRegistry,
} from 'sentry/views/seerExplorer/contexts/llmContext';
import {
  useSeerExplorerChatDispatch,
  useSeerExplorerChatState,
} from 'sentry/views/seerExplorer/seerExplorerChatStateContext';
import {useSeerExplorerContext} from 'sentry/views/seerExplorer/useSeerExplorerContext';
import {usePageRouteString} from 'sentry/views/seerExplorer/utils';

import {hasStructuredPageContext} from './usePageContextCapture';

/**
 * For an "Ask Seer" entry point: attaches a chip whose node goes under the
 * LLM context node the entry point sits in. Undefined on pages whose page
 * context is an ASCII rendering, which can't carry the chip to Seer.
 */
export function useAddContextChip():
  | ((chips: ContextChip | ContextChip[]) => void)
  | undefined {
  const {addContextChip} = useSeerExplorerContext();
  const parentNodeId = useContext(LLMNodeContext);
  const route = usePageRouteString();

  const add = useCallback(
    (chips: ContextChip | ContextChip[]) => {
      const withParent = (chip: ContextChip) => ({...chip, parentNodeId});
      addContextChip(Array.isArray(chips) ? chips.map(withParent) : withParent(chips));
    },
    [addContextChip, parentNodeId]
  );

  return hasStructuredPageContext(route) ? add : undefined;
}

/**
 * Keeps an `attached-context` node in the LLM context registry for each chip
 * attached, so the page context sent with a message carries them the way it
 * carries a table selection. A chip whose parent node goes away, such as when
 * its page unmounts, is dropped along with its node.
 */
export function useContextChipNodes() {
  const {contextChips} = useSeerExplorerChatState();
  const dispatch = useSeerExplorerChatDispatch();
  const {getOverlayNodes, registerNode, subscribe, unregisterNode, updateNodeData} =
    useLLMContextRegistry();
  // Node id to the parent and data it was last given.
  const registeredRef = useRef(new Map<string, {data: string; parentNodeId?: string}>());

  useEffect(() => {
    const nodeIds = new Set(getOverlayNodes().map(node => node.nodeId));
    const registered = registeredRef.current;
    const next = new Map<string, {data: string; parentNodeId?: string}>();
    const orphans: ContextChip[] = [];

    for (const chip of contextChips) {
      const nodeId = getContextChipNodeId(chip);
      if (chip.parentNodeId && !nodeIds.has(chip.parentNodeId)) {
        // E.g. a failed send put back a chip whose page has since unmounted.
        orphans.push(chip);
        continue;
      }
      const data = JSON.stringify(getContextChipNodeData(chip));
      const {parentNodeId} = chip;
      next.set(nodeId, {data, parentNodeId});
      const previous = registered.get(nodeId);
      // Attaching the same item from elsewhere on the page moves its node there.
      if (!previous || previous.parentNodeId !== parentNodeId) {
        registerNode(nodeId, 'attached-context', parentNodeId);
      }
      if (previous?.data !== data) {
        updateNodeData(nodeId, JSON.parse(data));
      }
    }
    // Forget removed nodes before unregistering them, so the listener below
    // doesn't take their removal for their parent going away.
    registeredRef.current = next;
    for (const nodeId of registered.keys()) {
      if (!next.has(nodeId)) {
        unregisterNode(nodeId);
      }
    }

    if (orphans.length > 0) {
      dispatch({
        type: 'set context chips',
        payload: contextChips.filter(chip => !orphans.includes(chip)),
      });
    }
  }, [
    contextChips,
    dispatch,
    getOverlayNodes,
    registerNode,
    unregisterNode,
    updateNodeData,
  ]);

  // The registry removes a node with its parent, so drop the chip with it.
  useEffect(
    () =>
      subscribe(() => {
        const nodeIds = new Set(getOverlayNodes().map(node => node.nodeId));
        const remaining = contextChips.filter(chip => {
          const nodeId = getContextChipNodeId(chip);
          return !registeredRef.current.has(nodeId) || nodeIds.has(nodeId);
        });
        if (remaining.length < contextChips.length) {
          for (const chip of contextChips) {
            if (!remaining.includes(chip)) {
              registeredRef.current.delete(getContextChipNodeId(chip));
            }
          }
          dispatch({type: 'set context chips', payload: remaining});
        }
      }),
    [contextChips, dispatch, getOverlayNodes, subscribe]
  );

  useEffect(
    () => () => {
      for (const nodeId of registeredRef.current.keys()) {
        unregisterNode(nodeId);
      }
      registeredRef.current = new Map();
    },
    [unregisterNode]
  );
}
