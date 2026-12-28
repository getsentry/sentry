import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useEffectEvent,
  useState,
} from 'react';

import type {TeamKeyTransactions} from 'sentry/actionCreators/performance';
import {
  fetchTeamKeyTransactions,
  toggleKeyTransaction,
} from 'sentry/actionCreators/performance';
import {t} from 'sentry/locale';
import type {Organization, Team} from 'sentry/types/organization';
import type {Project} from 'sentry/types/project';
import {useApi} from 'sentry/utils/useApi';

export type TeamSelection = {
  action: 'key' | 'unkey';
  project: Project;
  teamIds: string[];
  transactionName: string;
};

export type TeamKeyTransactionManagerChildrenProps = {
  counts: Map<string, number> | null;
  error: string | null;
  getKeyedTeams: (project: string, transactionName: string) => Set<string> | null;
  handleToggleKeyTransaction: (selection: TeamSelection) => void;
  isLoading: boolean;
  teams: Team[];
};

const TeamKeyTransactionsManagerContext =
  createContext<TeamKeyTransactionManagerChildrenProps>({
    teams: [],
    isLoading: false,
    error: null,
    counts: null,
    getKeyedTeams: () => null,
    handleToggleKeyTransaction: () => {},
  });

type Props = {
  children: React.ReactNode;
  organization: Organization;
  selectedTeams: string[];
  teams: Team[];
  selectedProjects?: string[];
};

type State = Pick<TeamKeyTransactionManagerChildrenProps, 'error'> & {
  /**
   * The refetch key of the last fetch that finished
   */
  loadedKey: string | null;
  teamKeyTransactions: TeamKeyTransactions;
};

const initialState: State = {loadedKey: null, error: null, teamKeyTransactions: []};

export function Provider({
  children,
  organization,
  selectedProjects,
  selectedTeams,
  teams,
}: Props) {
  const api = useApi();

  const [state, setState] = useState<State>(initialState);
  // Callers pass referentially new selectedTeams and selectedProjects on many
  // renders, so refetch only when their contents change
  const refetchKey = JSON.stringify({
    organization: organization.slug,
    selectedTeams,
    selectedProjects,
  });

  const fetchSelectedTeamKeyTransactions = useEffectEvent(() =>
    fetchTeamKeyTransactions(api, organization.slug, selectedTeams, selectedProjects)
  );

  useEffect(() => {
    let ignore = false;

    fetchSelectedTeamKeyTransactions().then(
      teamKeyTransactions => {
        if (!ignore) {
          setState({loadedKey: refetchKey, error: null, teamKeyTransactions});
        }
      },
      (err: any) => {
        if (!ignore) {
          setState({
            loadedKey: refetchKey,
            error: err.responseJSON?.detail ?? t('Error fetching team key transactions'),
            teamKeyTransactions: [],
          });
        }
      }
    );

    return () => {
      ignore = true;
    };
  }, [refetchKey]);

  function getCounts(teamKeyTransactions: TeamKeyTransactions) {
    const counts = new Map<string, number>();

    teamKeyTransactions.forEach(({team, count}) => {
      counts.set(team, count);
    });

    return counts;
  }

  const getKeyedTeams = useCallback(
    (projectId: string, transactionName: string) => {
      const keyedTeams = new Set<string>();

      state.teamKeyTransactions.forEach(({team, keyed}) => {
        const isKeyedByTeam = keyed.find(
          keyedTeam =>
            keyedTeam.project_id === projectId &&
            keyedTeam.transaction === transactionName
        );
        if (isKeyedByTeam) {
          keyedTeams.add(team);
        }
      });

      return keyedTeams;
    },
    [state.teamKeyTransactions]
  );

  const handleToggleKeyTransaction = useCallback(
    async (selection: TeamSelection) => {
      const {teamKeyTransactions} = state;
      const {action, project, transactionName, teamIds} = selection;
      const isKeyTransaction = action === 'unkey';

      const teamIdSet = new Set(teamIds);

      const newTeamKeyTransactions = teamKeyTransactions.map(({team, count, keyed}) => {
        if (!teamIdSet.has(team)) {
          return {team, count, keyed};
        }

        if (isKeyTransaction) {
          return {
            team,
            count: count - 1,
            keyed: keyed.filter(
              keyTransaction =>
                keyTransaction.project_id !== project.id ||
                keyTransaction.transaction !== transactionName
            ),
          };
        }
        return {
          team,
          count: count + 1,
          keyed: [...keyed, {project_id: project.id, transaction: transactionName}],
        };
      });

      try {
        await toggleKeyTransaction(
          api,
          isKeyTransaction,
          organization.slug,
          [project.id],
          transactionName,
          teamIds
        );
        setState(previousState => ({
          ...previousState,
          teamKeyTransactions: newTeamKeyTransactions,
        }));
      } catch (err: any) {
        setState(previousState => ({
          ...previousState,
          error: err.responseJSON?.detail ?? null,
        }));
      }
    },
    [api, organization.slug, state]
  );

  const childrenProps: TeamKeyTransactionManagerChildrenProps = {
    teams,
    isLoading: state.loadedKey !== refetchKey,
    error: state.error,
    counts: getCounts(state.teamKeyTransactions),
    getKeyedTeams,
    handleToggleKeyTransaction,
  };

  return (
    <TeamKeyTransactionsManagerContext value={childrenProps}>
      {children}
    </TeamKeyTransactionsManagerContext>
  );
}

export const Consumer = TeamKeyTransactionsManagerContext.Consumer;

export function useTeamKeyTransactions() {
  return useContext(TeamKeyTransactionsManagerContext);
}
