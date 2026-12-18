import {getDuration} from '@sentry/scraps/duration';
import type {TagVariant} from '@sentry/scraps/theme';
import {Tooltip} from '@sentry/scraps/tooltip';

import {tct} from 'sentry/locale';

/** Hide comparisons below this delta so tiny, noisy differences aren't shown. */
export const MIN_PCT_DURATION_DIFFERENCE = 10;

export type DurationComparison = {
  deltaPct: number;
  deltaText: React.JSX.Element;
  status: 'faster' | 'slower' | 'equal';
  variant: TagVariant;
} | null;

export const getDurationComparison = (
  baseline: number | undefined,
  duration: number,
  baseDescription?: string
): DurationComparison => {
  if (!baseline) {
    return null;
  }

  const delta = duration - baseline;
  const deltaPct = Math.round(Math.abs((delta / baseline) * 100));
  const status = delta > 0 ? 'slower' : delta < 0 ? 'faster' : 'equal';
  const variant =
    status === 'faster' ? 'success' : status === 'slower' ? 'danger' : 'muted';

  const formattedBaseDuration = (
    <Tooltip title={baseDescription} showUnderline underlineColor={variant}>
      {getDuration(baseline, {precision: 2, style: 'short'})}
    </Tooltip>
  );

  const deltaText =
    status === 'equal'
      ? tct('equal to avg [formattedBaseDuration]', {formattedBaseDuration})
      : status === 'faster'
        ? tct('[deltaPct] faster than avg [formattedBaseDuration]', {
            formattedBaseDuration,
            deltaPct: `${deltaPct}%`,
          })
        : tct('[deltaPct] slower than avg [formattedBaseDuration]', {
            formattedBaseDuration,
            deltaPct: `${deltaPct}%`,
          });

  return {deltaPct, status, deltaText, variant};
};
