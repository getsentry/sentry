import {useEffect, useMemo} from 'react';
import {useQuery} from '@tanstack/react-query';
import {useStore} from 'zustand';
import {useShallow} from 'zustand/react/shallow';

import {TeamStore} from 'sentry/stores/teamStore';
import type {Team} from 'sentry/types/organization';

import {apiOptions} from './api/apiOptions';
import {useOrganization} from './useOrganization';

interface UseTeamsById {
  ids: string[] | undefined;
}

interface UseTeamsBySlug {
  slugs: string[] | undefined;
}

interface UseAllTeams {}

/**
 * ids[] and slugs[] are split to ensure that only one is provided
 */
type UseTeamOptions = UseTeamsById | UseTeamsBySlug | UseAllTeams;

interface UseTeamsResult {
  isError: boolean | null;
  isLoading: boolean;
  teams: Team[];
}

function teamsApiOptions(orgSlug: string, property: 'id' | 'slug', values: string[]) {
  // The teams endpoint reads `slug:a,b` as a single slug, so send one token per value.
  const query = values.map(value => `${property}:${value}`).join(' ');

  return apiOptions.as<Team[]>()('/organizations/$organizationIdOrSlug/teams/', {
    path: {organizationIdOrSlug: orgSlug},
    query: {query},
    staleTime: 0,
  });
}

/**
 * example usage:
 * ```ts
 * const {teams, isLoading, isError} = useTeamsV2({slugs: ['project-slug']});
 * ```
 */
export function useTeamsById(options: UseTeamOptions = {}): UseTeamsResult {
  const organization = useOrganization({allowNull: true});
  const storeState = useStore(
    TeamStore,
    useShallow(state => ({loading: state.loading, teams: state.teams}))
  );

  const teamQueryValues = useMemo<{
    property: 'id' | 'slug';
    values: Set<string> | undefined;
  } | null>(() => {
    if ('ids' in options && options.ids?.length) {
      return {property: 'id', values: new Set(options.ids)};
    }

    if ('slugs' in options && options.slugs?.length) {
      return {property: 'slug', values: new Set(options.slugs)};
    }

    return null;
  }, [options]);

  const missingValues = teamQueryValues?.values
    ? Array.from(teamQueryValues.values).filter(
        value => !storeState.teams.some(team => team[teamQueryValues.property] === value)
      )
    : [];

  // Wait until the store has loaded to start fetching
  const shouldConsiderFetching = !!organization?.slug && !storeState.loading;
  // Only fetch if there are missing teams
  const hasMissing = missingValues.length > 0;
  const queryEnabled = shouldConsiderFetching && hasMissing;

  const {
    data: additionalTeams = [],
    isPending,
    isError,
  } = useQuery({
    ...(teamQueryValues
      ? teamsApiOptions(organization?.slug ?? '', teamQueryValues.property, missingValues)
      : apiOptions.as<Team[]>()('/organizations/$organizationIdOrSlug/teams/', {
          path: {organizationIdOrSlug: organization?.slug ?? ''},
          staleTime: 0,
        })),
    enabled: queryEnabled,
  });

  // Save additional teams to the team store
  useEffect(() => {
    if (additionalTeams.length > 0) {
      TeamStore.loadInitialData(additionalTeams);
    }
  }, [additionalTeams]);

  const teams = useMemo<Team[]>(() => {
    return teamQueryValues
      ? storeState.teams.filter(team =>
          teamQueryValues.values?.has(team[teamQueryValues.property])
        )
      : storeState.teams;
  }, [storeState.teams, teamQueryValues]);

  return {
    teams,
    isLoading: queryEnabled ? isPending : storeState.loading,
    isError: queryEnabled ? isError : null,
  };
}
