import type {ComponentType} from 'react';
import {IconGraph} from '@sentry/icons/graph';
import {IconLab} from '@sentry/icons/lab';
import {IconSeer} from '@sentry/icons/seer';
import {IconStack} from '@sentry/icons/stack';
import type {SVGIconProps} from '@sentry/icons/svgIcon';

import type {AutofixExplorerStep} from 'sentry/components/events/autofix/useExplorerAutofix';
import {tn} from 'sentry/locale';

type ContextChipBase = {
  /** JSON describing the item, as the entry point captured it. */
  data: unknown;
  /** Unique within the item's type, so attaching the same item twice counts it once. */
  id: string;
  /** The LLM context node the entry point sits in, which the item's node goes under. */
  parentNodeId?: string;
  /** What the item is called, for the chip's tooltip. */
  title?: string;
};

/**
 * One item an "Ask Seer" entry point attached to the composer draft. While
 * attached, it's an `attached-context` node of the page's LLM context, so it
 * goes out with the next message the user sends. The composer shows one chip
 * per type, counting the items of that type.
 */
export type ContextChip =
  | (ContextChipBase & {
      type: 'widget' | 'investigation' | 'hypothesis' | 'investigation-block';
    })
  | (ContextChipBase & {step: AutofixExplorerStep; type: 'autofix-step'});

export function getContextChipKey(chip: ContextChip): string {
  return `${chip.type}:${chip.id}`;
}

export function getContextChipLabel(type: ContextChip['type'], count: number): string {
  switch (type) {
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

/** The attached items grouped by type, in the order each type was first attached. */
export function groupContextChips(
  chips: readonly ContextChip[]
): Array<{items: ContextChip[]; type: ContextChip['type']}> {
  const groups = new Map<ContextChip['type'], ContextChip[]>();
  for (const chip of chips) {
    const group = groups.get(chip.type);
    if (group) {
      group.push(chip);
    } else {
      groups.set(chip.type, [chip]);
    }
  }
  return Array.from(groups, ([type, items]) => ({type, items}));
}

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

/** The id of a chip's node in the LLM context registry. */
export function getContextChipNodeId(chip: ContextChip): string {
  return `attached-context:${getContextChipKey(chip)}`;
}

/** What a chip's `attached-context` node tells Seer. */
export function getContextChipNodeData(chip: ContextChip) {
  return {
    contextHint:
      `The user attached this ${chip.type} to their message with "Ask Seer". ` +
      'When they refer to "this" or "it", they most likely mean it.',
    itemType: chip.type,
    title: chip.title,
    data: chip.data,
  };
}
