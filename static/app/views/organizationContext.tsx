import {useEffect, useRef, useState, type ReactNode} from 'react';
import * as Sentry from '@sentry/react';
import {useStore} from 'zustand';
import {useShallow} from 'zustand/react/shallow';

import {switchOrganization} from 'sentry/actionCreators/organizations';
import {openSudo} from 'sentry/actionCreators/sudoModal';
import {
  useBootstrapOrganizationQuery,
  useBootstrapProjectsQuery,
  useBootstrapTeamsQuery,
} from 'sentry/bootstrap/bootstrapRequests';
import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {DEPLOY_PREVIEW_CONFIG} from 'sentry/constants';
import {ConfigStore} from 'sentry/stores/configStore';
import {OrganizationsStore} from 'sentry/stores/organizationsStore';
import {OrganizationStore} from 'sentry/stores/organizationStore';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import {TeamStore} from 'sentry/stores/teamStore';
import type {User} from 'sentry/types/user';
import {getErrorLogAttributes} from 'sentry/utils/getErrorLogAttributes';
import {shutdownIntercom} from 'sentry/utils/intercom';
import {OrganizationContext} from 'sentry/utils/organizationContext';
import {useParams} from 'sentry/utils/useParams';

interface Props {
  children: ReactNode;
}

/**
 * Record if the organization was bootstrapped in the last 10 minutes
 */
function setRecentBootstrapTag(orgSlug: string) {
  const previousBootstrapKey = `previous-bootstrap-${orgSlug}`;
  try {
    const previousBootstrapTime = localStorage.getItem(previousBootstrapKey);
    const isRecentBoot = previousBootstrapTime
      ? Date.now() - Number(previousBootstrapTime) < 10 * 60 * 1000
      : false;
    Sentry.setTag('is_recent_boot', isRecentBoot);
    Sentry.setAttribute('is_recent_boot', isRecentBoot);
    localStorage.setItem(previousBootstrapKey, `${Date.now()}`);
  } catch {
    // Ignore errors
  }
}
/**
 * Context provider responsible for loading the organization into the
 * OrganizationStore if it is not already present.
 */
export function OrganizationContextProvider({children}: Props) {
  const {lastOrganization, user: configUser} = useStore(
    ConfigStore,
    useShallow(state => ({lastOrganization: state.lastOrganization, user: state.user}))
  );
  const organizations = useStore(OrganizationsStore, state => state.organizations);
  const {organization, error} = useStore(
    OrganizationStore,
    useShallow(state => ({organization: state.organization, error: state.error}))
  );
  const lastOrganizationSlug = lastOrganization ?? organizations[0]?.slug ?? null;
  const params = useParams<{orgId?: string}>();
  const spanRef = useRef<Sentry.Span | null>(null);

  // XXX(epurkhiser): When running in deploy preview mode customer domains are
  // not supported correctly. Do NOT use the customer domain from the params.
  const orgSlug = DEPLOY_PREVIEW_CONFIG
    ? lastOrganizationSlug
    : params.orgId || lastOrganizationSlug;

  // The organization the stores were last cleared for. While it differs from
  // `orgSlug` they still hold the previous organization and must be cleared
  // before they are loaded again, even if the new data is already cached.
  const [storesOrgSlug, setStoresOrgSlug] = useState(organization?.slug ?? orgSlug);
  const skipStoreUpdate = storesOrgSlug !== orgSlug;

  const {isPending: isOrganizationPending} = useBootstrapOrganizationQuery(orgSlug, {
    skipStoreUpdate,
  });
  const {isPending: isTeamsPending} = useBootstrapTeamsQuery(orgSlug, {skipStoreUpdate});
  const {isPending: isProjectsPending} = useBootstrapProjectsQuery(orgSlug, {
    skipStoreUpdate,
  });
  const bootstrapIsPending = isOrganizationPending || isTeamsPending || isProjectsPending;

  useEffect(() => {
    // Clear stores when the org slug changes
    if (skipStoreUpdate) {
      OrganizationStore.reset();
      ProjectsStore.reset();
      TeamStore.reset();
      PageFiltersStore.onReset();
      // The stores are now empty, so the bootstrap queries may load into them.
      // oxlint-disable-next-line react/set-state-in-effect
      setStoresOrgSlug(orgSlug);
    }
  }, [orgSlug, skipStoreUpdate]);

  useEffect(() => {
    if (!orgSlug) {
      OrganizationStore.setNoOrganization();
      return;
    }

    if (bootstrapIsPending && !spanRef.current) {
      // Measure the time it takes to bootstrap all three requests
      setRecentBootstrapTag(orgSlug);
      spanRef.current = Sentry.startInactiveSpan({
        name: 'ui.bootstrap',
        op: 'ui.render',
        forceTransaction: true,
      });
    }

    if (!bootstrapIsPending && spanRef.current) {
      spanRef.current.end();
      spanRef.current = null;
    }
  }, [bootstrapIsPending, orgSlug]);

  // XXX(epurkhiser): User may be null in some scenarios at this point in app
  // boot. We should fix the types here in the future
  const user: User | null = configUser;

  // It may be possible for the user to use the sudo modal to load the organization.
  useEffect(() => {
    if (!error) {
      // If the user has an active staff session, the response will not return a
      // 403 but access scopes will be an empty list.
      if (user?.isSuperuser && user?.isStaff && organization?.access?.length === 0) {
        openSudo({accessMode: 'superuser', closeEvents: 'none'});
      }

      return;
    }

    if (user?.isSuperuser && error.status === 403) {
      const detail: unknown = error.responseJSON?.detail;
      const extra: unknown =
        typeof detail === 'object' && detail !== null
          ? (detail as Record<string, unknown>).extra
          : undefined;
      const targetOrgSlug: unknown =
        typeof extra === 'object' && extra !== null
          ? (extra as Record<string, unknown>).orgSlug
          : undefined;

      openSudo({
        accessMode: 'superuser',
        orgSlug: typeof targetOrgSlug === 'string' ? targetOrgSlug : undefined,
        closeEvents: 'none',
      });
    }

    Sentry.logger.error('Failed to load organization', getErrorLogAttributes(error));
  }, [user, error, organization]);

  // Switch organizations when the orgId changes
  const lastOrgId = useRef(orgSlug);

  useEffect(() => {
    if (orgSlug && lastOrgId.current !== orgSlug) {
      // Only switch on: org1 -> org2
      // Not on: undefined -> org1
      // Also avoid: org1 -> undefined -> org1
      if (lastOrgId.current) {
        switchOrganization();
        // Shutdown Intercom so it re-initializes with new org context on next use
        shutdownIntercom();
      }

      lastOrgId.current = orgSlug;
    }
  }, [orgSlug]);

  return <OrganizationContext value={organization}>{children}</OrganizationContext>;
}
