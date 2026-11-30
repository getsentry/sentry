import type {ComponentType} from 'react';
import {IconGraph} from '@sentry/icons/graph';
import {IconLab} from '@sentry/icons/lab';
import {IconSeer} from '@sentry/icons/seer';
import {IconStack} from '@sentry/icons/stack';
import type {SVGIconProps} from '@sentry/icons/svgIcon';

import {tn} from 'sentry/locale';

/**
 * Something an "Ask Seer" entry point attached to the composer draft. While
 * attached, it's an `attached-context` node of the page's LLM context, so it
 * goes out with the next message the user sends.
 */
export type ContextChip = {
  /** JSON describing the item, as the entry point captured it. */
  data: unknown;
  /** Unique within the chip's type, so attaching the same item twice keeps one chip. */
  id: string;
  type: 'widget' | 'investigation' | 'hypothesis' | 'investigation-block';
  /** How many items the chip stands for, like every hypothesis on a panel. */
  count?: number;
  /** The LLM context node the entry point sits in, which the chip's node goes under. */
  parentNodeId?: string;
  /** What the item is called, for the chip's tooltip. */
  title?: string;
};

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
    default:
      throw new Error('Unknown context chip type');
  }
}

// None of these is a Seer embed, so they don't come from SEER_EMBED_ICONS.
export const CONTEXT_CHIP_ICONS: Record<
  ContextChip['type'],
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
    count: chip.count,
    data: chip.data,
  };
}
