import {Fragment, lazy, Suspense} from 'react';
import {IconFire} from '@sentry/icons/fire';

import {Stack} from '@sentry/scraps/layout';

import {ErrorBoundary} from 'sentry/components/errorBoundary';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {t} from 'sentry/locale';
import type {StatuspageIncident} from 'sentry/types/system';
import {useServiceIncidents} from 'sentry/utils/useServiceIncidents';

import {PrimaryNavigation, usePrimaryNavigationButtonOverlay} from './components';

// Incident updates are markdown; keep marked and dompurify out of the shell.
const ServiceIncidentDetails = lazy(() =>
  import('sentry/components/serviceIncidentDetails').then(m => ({
    default: m.ServiceIncidentDetails,
  }))
);

function ServiceIncidentsButton({incidents}: {incidents: StatuspageIncident[]}) {
  const {
    isOpen,
    triggerProps: overlayTriggerProps,
    overlayProps,
  } = usePrimaryNavigationButtonOverlay();

  return (
    <Fragment>
      <PrimaryNavigation.Button
        analyticsKey="statusupdate"
        label={t('Service status')}
        indicator="danger"
        buttonProps={{...overlayTriggerProps, icon: <IconFire />}}
      />
      {isOpen && (
        <PrimaryNavigation.ButtonOverlay overlayProps={overlayProps}>
          {/* A failed chunk shows an error in the overlay instead of removing the button. */}
          <ErrorBoundary mini>
            <Suspense fallback={<LoadingIndicator mini />}>
              <Stack as="ul" padding="0" gap="md">
                {incidents.map(incident => (
                  <Stack key={incident.id} as="li">
                    <ServiceIncidentDetails incident={incident} />
                  </Stack>
                ))}
              </Stack>
            </Suspense>
          </ErrorBoundary>
        </PrimaryNavigation.ButtonOverlay>
      )}
    </Fragment>
  );
}
export function PrimaryNavigationServiceIncidents() {
  const {data: incidents = []} = useServiceIncidents();

  if (!incidents?.length) {
    return null;
  }

  return <ServiceIncidentsButton incidents={incidents} />;
}
