import {useEffect, useState} from 'react';
import * as Sentry from '@sentry/react';

import {toast} from '@sentry/scraps/toast';

import {ErrorBoundary} from 'sentry/components/errorBoundary';
import {t} from 'sentry/locale';
import {useLocation} from 'sentry/utils/useLocation';
import {useOrganization} from 'sentry/utils/useOrganization';

import {EMPTY_DASHBOARD} from './data';
import {DashboardDetailWithInjectedProps as DashboardDetail} from './detail';
import {getDraftDashboardFromHash} from './draftDashboard';
import type {DashboardDetails, Widget} from './types';
import {DashboardState} from './types';
import {cloneDashboard} from './utils';

export default function CreateDashboard() {
  const location = useLocation();
  const organization = useOrganization();

  const [draft] = useState(() => getDraftDashboardFromHash(location.hash));

  const [dashboard] = useState<DashboardDetails>(() => {
    const base =
      draft?.status === 'valid' ? draft.dashboard : cloneDashboard(EMPTY_DASHBOARD);
    if (location.state?.widgets?.length) {
      return {...base, widgets: location.state.widgets as Widget[]};
    }
    return base;
  });

  useEffect(() => {
    if (!draft) {
      return;
    }
    Sentry.metrics.count('dashboards.draft.load', 1, {
      attributes: {organization_slug: organization.slug, status: draft.status},
    });
    if (draft.status === 'invalid') {
      toast.error(t("Couldn't load the dashboard from this link"));
    }
  }, [draft, organization.slug]);

  return (
    <ErrorBoundary>
      <DashboardDetail initialState={DashboardState.CREATE} dashboard={dashboard} />
    </ErrorBoundary>
  );
}
