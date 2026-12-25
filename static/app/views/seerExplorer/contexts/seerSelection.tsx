import {useCallback, useMemo, useSyncExternalStore} from 'react';

import {t, tn} from 'sentry/locale';

import {LLM_CONTEXT_MAX_ROWS, useLLMContextRegistry} from './llmContext';
import {useRegisterLLMContext} from './registerLLMContext';

interface SelectionLabels {
  /** "All issues", for a "select all matching" selection whatever its size. */
  all: () => string;
  /** "all 1,000 matching issues", the count behind `all`. */
  allCount: (count: number) => string;
  /** "3 issues". */
  some: (count: number) => string;
}

const SELECTION_LABELS = {
  issue: {
    some: count => tn('%s issue', '%s issues', count),
    all: () => t('All issues'),
    allCount: count => tn('all %s matching issue', 'all %s matching issues', count),
  },
  replay: {
    some: count => tn('%s replay', '%s replays', count),
    all: () => t('All replays'),
    allCount: count => tn('all %s matching replay', 'all %s matching replays', count),
  },
  monitor: {
    some: count => tn('%s monitor', '%s monitors', count),
    all: () => t('All monitors'),
    allCount: count => tn('all %s matching monitor', 'all %s matching monitors', count),
  },
  alert: {
    some: count => tn('%s alert', '%s alerts', count),
    all: () => t('All alerts'),
    allCount: count => tn('all %s matching alert', 'all %s matching alerts', count),
  },
} satisfies Record<string, SelectionLabels>;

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
  /** "Select all matching" is on, so the selection includes rows the page has not loaded. */
  allSelected?: boolean;
  /** How many rows "select all matching" selects, when the table knows it. */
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
          ? ' The selection also includes rows matching the current query that the page has not loaded.'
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
  allSelected: boolean;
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
      allSelected: Boolean(data.allSelected),
    });
  }, [getOverlayNodes, isNodeExcluded]);
  const key = useSyncExternalStore(subscribe, getKey, getKey);

  return useMemo(() => {
    if (!key) {
      return {selection: null, isIncluded: false, setIncluded: () => {}};
    }
    const {nodeId, isIncluded, itemType, count, allSelected} = JSON.parse(key) as {
      allSelected: boolean;
      count: number;
      isIncluded: boolean;
      itemType: SeerSelectionItemType;
      nodeId: string;
    };
    const selection: SeerSelectionSummary = {itemType, count, allSelected};
    return {
      selection,
      isIncluded,
      setIncluded: (included: boolean) => setNodeExcluded(nodeId, !included),
    };
  }, [key, setNodeExcluded]);
}

/**
 * The tag's label, and for a "select all matching" selection, whose label
 * leaves out the count, the count it stands for.
 */
export function getSeerSelectionLabel({
  allSelected,
  count,
  itemType,
}: SeerSelectionSummary): {label: string; countLabel?: string} {
  const labels = SELECTION_LABELS[itemType];
  return allSelected
    ? {label: labels.all(), countLabel: labels.allCount(count)}
    : {label: labels.some(count)};
}
