import {useCallback, useMemo, useSyncExternalStore} from 'react';

import {tn} from 'sentry/locale';

import {LLM_CONTEXT_MAX_ROWS, useLLMContextRegistry} from './llmContext';
import {useRegisterLLMContext} from './registerLLMContext';

const SELECTION_LABELS = {
  issue: (count: number) => tn('%s issue', '%s issues', count),
  replay: (count: number) => tn('%s replay', '%s replays', count),
  monitor: (count: number) => tn('%s monitor', '%s monitors', count),
  alert: (count: number) => tn('%s alert', '%s alerts', count),
} satisfies Record<string, (count: number) => string>;

export type SeerSelectionItemType = keyof typeof SELECTION_LABELS;

/**
 * What a `selection` node tells Seer about the rows selected in a table.
 */
interface SeerSelectionNodeData {
  allSelected: boolean;
  contextHint: string;
  itemType: SeerSelectionItemType;
  selectedCount: number;
  selectedItems: Array<Record<string, unknown>>;
}

interface SeerSelectionContextOptions<T extends {id: string}> {
  itemType: SeerSelectionItemType;
  /** The rows the page has loaded. */
  rows: readonly T[];
  /** The selected row ids, or `'all'` for every loaded row. */
  selectedIds: 'all' | ReadonlySet<string> | readonly string[];
  /** The fields Seer gets for a selected row. Keep it a stable function. */
  toSummary: (row: T) => Record<string, unknown>;
  /** Every row matching the query is selected, including rows the page has not loaded. */
  allSelected?: boolean;
  /** How many rows match the query, when the table knows it, for "select all N matching". */
  total?: number;
}

/**
 * Tells Seer which rows are selected in a table, as a `selection` node in the
 * page's LLM context. The node exists only while rows are selected, under the
 * page's own node, and the composer shows it as a tag the user can turn off.
 */
export function useSeerSelectionContext<T extends {id: string}>({
  itemType,
  rows,
  selectedIds,
  toSummary,
  allSelected: allInQuerySelected,
  total,
}: SeerSelectionContextOptions<T>) {
  const data = useMemo((): SeerSelectionNodeData | undefined => {
    const ids = selectedIds === 'all' ? null : new Set(selectedIds);
    const allSelected = allInQuerySelected ?? ids === null;
    const selectedRows =
      ids === null || allSelected ? rows : rows.filter(row => ids.has(row.id));
    // Some tables keep their selection across pages, so it can hold rows the
    // page no longer shows. Those still count, though Seer can't see their details.
    const selectedCount =
      ids === null ? selectedRows.length : Math.max(ids.size, selectedRows.length);
    if (selectedCount === 0) {
      return undefined;
    }
    return {
      contextHint:
        `Rows the user selected in the ${itemType} table on this page. ` +
        'When the user refers to "these", "the selected ones" or "this", they most likely mean these rows. ' +
        `selectedCount is how many rows are selected; selectedItems lists up to ${LLM_CONTEXT_MAX_ROWS} of them.` +
        (allSelected
          ? ' Every row matching the current query is selected, including rows the page has not loaded.'
          : ''),
      itemType,
      selectedCount:
        allSelected && total !== undefined
          ? Math.max(total, selectedCount)
          : selectedCount,
      allSelected,
      selectedItems: selectedRows.slice(0, LLM_CONTEXT_MAX_ROWS).map(toSummary),
    };
  }, [allInQuerySelected, itemType, rows, selectedIds, toSummary, total]);

  useRegisterLLMContext('selection', data);
}

interface SeerSelectionSummary {
  count: number;
  itemType: SeerSelectionItemType;
}

/**
 * The selection a table registered with `useSeerSelectionContext`, and whether
 * Seer receives it, for the composer's tag.
 */
export function useSeerSelection() {
  const {getOverlayNodes, isNodeExcluded, setNodeExcluded, subscribe} =
    useLLMContextRegistry();

  // A string, so the store reads as unchanged until the selection itself changes.
  const getKey = useCallback(() => {
    const node = getOverlayNodes().find(({nodeType}) => nodeType === 'selection');
    const data = node?.data as Partial<SeerSelectionNodeData> | undefined;
    if (!node || !data?.itemType || !data.selectedCount) {
      return '';
    }
    return JSON.stringify({
      nodeId: node.nodeId,
      isIncluded: !isNodeExcluded(node.nodeId),
      itemType: data.itemType,
      count: data.selectedCount,
    });
  }, [getOverlayNodes, isNodeExcluded]);
  const key = useSyncExternalStore(subscribe, getKey, getKey);

  return useMemo(() => {
    if (!key) {
      return {selection: null, isIncluded: false, setIncluded: () => {}};
    }
    const {nodeId, isIncluded, itemType, count} = JSON.parse(key) as {
      count: number;
      isIncluded: boolean;
      itemType: SeerSelectionItemType;
      nodeId: string;
    };
    const selection: SeerSelectionSummary = {itemType, count};
    return {
      selection,
      isIncluded,
      setIncluded: (included: boolean) => setNodeExcluded(nodeId, !included),
    };
  }, [key, setNodeExcluded]);
}

export function getSeerSelectionLabel({count, itemType}: SeerSelectionSummary): string {
  return SELECTION_LABELS[itemType](count);
}
