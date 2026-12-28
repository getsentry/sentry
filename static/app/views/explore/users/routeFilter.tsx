import {IconFilter} from '@sentry/icons/filter';

import {CompactSelect} from '@sentry/scraps/compactSelect';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';

import {t} from 'sentry/locale';

import {useSessionRoutes} from './api';

interface RouteFilterProps {
  onChange: (route: string | null) => void;
  route: string | null;
  /**
   * Offer only the routes these sessions visited, as on a user's page.
   */
  userSessionIds?: string[];
}

/**
 * Narrows sessions to those whose spans visited a page or route: spans carry
 * the session's id, so a session matches when any of its spans has that
 * `transaction`.
 */
export function RouteFilter({route, onChange, userSessionIds}: RouteFilterProps) {
  const {routes, isPending} = useSessionRoutes({userSessionIds});
  // A route from the URL stays pickable even when the range has no spans on it.
  const values = route && !routes.includes(route) ? [route, ...routes] : routes;

  return (
    <CompactSelect
      search
      clearable
      loading={isPending}
      menuTitle={t('Page or route')}
      emptyMessage={t('No routes with session ids in this range')}
      value={route ?? undefined}
      options={values.map(value => ({value, label: value}))}
      onChange={option => onChange(option?.value ?? null)}
      trigger={triggerProps => (
        <OverlayTrigger.Button
          {...triggerProps}
          icon={<IconFilter />}
          aria-label={t('Filter by page or route')}
        >
          {route ?? t('All pages')}
        </OverlayTrigger.Button>
      )}
    />
  );
}
