import type {ComponentType} from 'react';
import {IconGraph} from '@sentry/icons/graph';
import {IconLab} from '@sentry/icons/lab';
import {IconSeer} from '@sentry/icons/seer';
import {IconStack} from '@sentry/icons/stack';
import type {SVGIconProps} from '@sentry/icons/svgIcon';

import type {AutofixExplorerStep} from 'sentry/components/events/autofix/useExplorerAutofix';
import {tn} from 'sentry/locale';

import type {
  LLMContextNodeSnapshot,
  LLMContextSnapshot,
} from './contexts/llmContextTypes';

type ContextChipBase = {
  /** JSON describing the item, as the entry point captured it. */
  data: unknown;
  /** Unique within the chip's type, so attaching the same item twice keeps one chip. */
  id: string;
  /** How many items the chip stands for, like every hypothesis on a panel. */
  count?: number;
  /** What the item is called, for the chip's tooltip. */
  title?: string;
};

/**
 * Something an "Ask Seer" entry point attached to the composer draft. It goes
 * out with the next message the user sends.
 */
export type ContextChip =
  | (ContextChipBase & {
      type: 'widget' | 'investigation' | 'hypothesis' | 'investigation-block';
    })
  | (ContextChipBase & {step: AutofixExplorerStep; type: 'autofix-step'});

export function getContextChipKey(chip: ContextChip): string {
  return `${chip.type}:${chip.id}`;
}

export function getContextChipLabel(chip: ContextChip): string {
  const count = chip.count ?? 1;
  switch (chip.type) {
    case 'widget':
      return tn('%s widget', '%s widgets', count);
    case 'investigation':
      return tn('%s investigation', '%s investigations', count);
    case 'hypothesis':
      return tn('%s hypothesis', '%s hypotheses', count);
    case 'investigation-block':
      return tn('%s block', '%s blocks', count);
    case 'autofix-step':
      return tn('%s autofix step', '%s autofix steps', count);
    default:
      throw new Error('Unknown context chip type');
  }
}

// None of these is a Seer embed, so they don't come from SEER_EMBED_ICONS. An
// autofix step uses SEER_AUTOFIX_STEP_ICONS, the autofix embed's per-step icon.
export const CONTEXT_CHIP_ICONS: Record<
  Exclude<ContextChip['type'], 'autofix-step'>,
  ComponentType<SVGIconProps>
> = {
  widget: IconGraph,
  investigation: IconStack,
  hypothesis: IconLab,
  'investigation-block': IconSeer,
};

/**
 * Copies a chip's data as plain JSON when it's attached, so it can't change
 * with the page before it's sent and always serializes.
 */
export function toContextChipData(data: unknown): unknown {
  try {
    const json = JSON.stringify(data);
    return json === undefined ? undefined : JSON.parse(json);
  } catch {
    // Not serializable (e.g. circular); the chip still says what was attached.
    return undefined;
  }
}

type ContextItem = {data: unknown; type: ContextChip['type']; title?: string};

/**
 * The context chips as Seer receives them. Both page context formats below
 * carry this, so the chips can move to their own field in one place.
 */
export function serializeContextChips(chips: readonly ContextChip[]): ContextItem[] {
  return chips.map(chip => ({type: chip.type, title: chip.title, data: chip.data}));
}

const CONTEXT_ITEMS_DESCRIPTION = 'The user attached these items to their message.';

/**
 * Adds the context chips to the page context sent with a message: as their
 * own node of the structured snapshot, or as a section after an ASCII
 * rendering. A stopgap until the chat endpoint takes attachments.
 */
export function addContextChipsToPageContext({
  chips,
  isStructured,
  screenshot,
  snapshot,
}: {
  chips: readonly ContextChip[];
  isStructured: boolean;
  screenshot: string | undefined;
  snapshot: LLMContextSnapshot | undefined;
}): string | undefined {
  if (chips.length === 0) {
    return screenshot;
  }
  const items = serializeContextChips(chips);

  if (isStructured && snapshot) {
    // The endpoint renders only the root nodes at the top priority, and only the
    // first ten of them, so this node goes first at that priority.
    const priority =
      snapshot.nodes.length > 0 ? Math.max(...snapshot.nodes.map(n => n.priority)) : 0;
    const node: LLMContextNodeSnapshot = {
      nodeType: 'context_items',
      priority,
      data: {description: CONTEXT_ITEMS_DESCRIPTION},
      children: items.map(({type, ...item}) => ({
        nodeType: type,
        priority,
        data: item,
        children: [],
      })),
    };
    return JSON.stringify({...snapshot, nodes: [node, ...snapshot.nodes]});
  }

  const section = [
    '## Attached context',
    CONTEXT_ITEMS_DESCRIPTION,
    '```json',
    JSON.stringify(items, null, 2),
    '```',
  ].join('\n');
  return screenshot ? `${screenshot}\n\n${section}` : section;
}
