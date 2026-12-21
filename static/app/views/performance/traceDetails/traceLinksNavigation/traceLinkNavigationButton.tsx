import {LinkButton} from '@sentry/scraps/button';

import {t} from 'sentry/locale';
import type {
  TraceItemResponseAttribute,
  TraceItemResponseLink,
} from 'sentry/views/explore/hooks/useTraceItemDetails';

import type {ConnectedTraceConnection} from './types';
import {useAdjacentTraceNavigation} from './useAdjacentTraceNavigation';

type TraceLinkNavigationButtonProps = {
  attributes: TraceItemResponseAttribute[];
  currentTraceStartTimestamp: number;
  direction: ConnectedTraceConnection;
  links?: TraceItemResponseLink[];
};

export function TraceLinkNavigationButton({
  direction,
  attributes,
  links,
  currentTraceStartTimestamp,
}: TraceLinkNavigationButtonProps) {
  const {ariaLabel, icon, tooltip, disabled, onClick, to} = useAdjacentTraceNavigation({
    direction,
    attributes,
    links,
    currentTraceStartTimestamp,
  });

  return (
    <LinkButton
      size="xs"
      icon={icon}
      aria-label={ariaLabel}
      tooltipProps={{
        position: 'top',
        delay: 400,
        'aria-label': t('Trace navigation'),
        title: tooltip,
      }}
      onClick={onClick}
      disabled={disabled}
      to={to}
    />
  );
}
