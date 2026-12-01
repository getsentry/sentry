import type {EntityHeaderTextTypography} from './items/entityHeaderText';

export const TITLE_HEIGHT = '22px';
export const STAT_VALUE_HEIGHT = '19px';
export const METADATA_TEXT_HEIGHT = '20px';
/**
 * Shared by every row beneath the title — subtitle and metadata — so they
 * keep one rhythm. Tall enough for "+N more", so a list that collapses,
 * expands or loads keeps the row's line height.
 */
export const CONTEXT_ROW_HEIGHT = '24px';

export const ROW_HEIGHT = '32px';

export const METADATA_TEXT_STYLES = {
  size: 'md',
  density: 'comfortable',
  wrap: 'nowrap',
} as const satisfies EntityHeaderTextTypography;
