import {IconStar} from '@sentry/icons/star';

import {Button} from '@sentry/scraps/button';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {Tooltip} from '@sentry/scraps/tooltip';

import {TeamKeyTransaction as TeamKeyTransactionComponent} from 'sentry/components/performance/teamKeyTransaction';
import * as TeamKeyTransactionManager from 'sentry/components/performance/teamKeyTransactionsManager';
import {t, tn} from 'sentry/locale';
import type {Organization} from 'sentry/types/organization';
import type {Project} from 'sentry/types/project';
import {defined} from 'sentry/utils/defined';
import type {EventView} from 'sentry/utils/discover/eventView';
import {isActiveSuperuser} from 'sentry/utils/isActiveSuperuser';
import {useProjects} from 'sentry/utils/useProjects';
import {useUserTeams} from 'sentry/utils/useUserTeams';

type BaseProps = {organization: Organization; transactionName: string};

type Props = BaseProps &
  TeamKeyTransactionManager.TeamKeyTransactionManagerChildrenProps & {project: Project};

function TeamKeyTransactionButtonContent({
  counts,
  getKeyedTeams,
  project,
  transactionName,
  isLoading,
  error,
  ...props
}: Props) {
  const keyedTeams = getKeyedTeams(project.id, transactionName);
  const keyedTeamsCount = keyedTeams?.size ?? 0;
  const disabled = isLoading || !!error;

  return (
    <TeamKeyTransactionComponent
      counts={counts}
      keyedTeams={keyedTeams}
      project={project}
      transactionName={transactionName}
      offset={8}
      size="md"
      trigger={(triggerProps, isOpen) => (
        <Tooltip
          disabled={disabled || isOpen}
          title={
            keyedTeams?.size
              ? project.teams
                  .filter(team => keyedTeams.has(team.id))
                  .map(({slug}) => slug)
                  .join(', ')
              : null
          }
        >
          <OverlayTrigger.Button
            {...triggerProps}
            disabled={disabled}
            showChevron={false}
            size="sm"
            icon={
              <IconStar
                isSolid={!!keyedTeamsCount}
                variant={keyedTeamsCount ? 'warning' : 'muted'}
              />
            }
          >
            {keyedTeamsCount
              ? tn('Starred for Team', 'Starred for Teams', keyedTeamsCount)
              : t('Star for Team')}
          </OverlayTrigger.Button>
        </Tooltip>
      )}
      {...props}
    />
  );
}

type WrapperProps = BaseProps & {eventView: EventView};

export function TeamKeyTransactionButton({
  eventView,
  organization,
  ...props
}: WrapperProps) {
  const {projects} = useProjects();
  const {teams: userTeams, isLoading: isLoadingTeams} = useUserTeams();
  // `useUserTeams` returns every team to org admins; only offer the teams the
  // user belongs to, unless they are a superuser.
  const teams = isActiveSuperuser() ? userTeams : userTeams.filter(team => team.isMember);

  if (eventView.project.length !== 1) {
    return (
      <Button disabled size="sm" icon={<IconStar />}>
        {t('Star for Team')}
      </Button>
    );
  }

  const projectId = String(eventView.project[0]);
  const project = projects.find(proj => proj.id === projectId);
  if (!defined(project)) {
    return (
      <Button disabled size="sm" icon={<IconStar />}>
        {t('Star for Team')}
      </Button>
    );
  }

  return (
    <TeamKeyTransactionManager.Provider
      organization={organization}
      teams={teams}
      selectedTeams={['myteams']}
      selectedProjects={[String(projectId)]}
    >
      <TeamKeyTransactionManager.Consumer>
        {({isLoading, ...results}) => (
          <TeamKeyTransactionButtonContent
            organization={organization}
            project={project}
            isLoading={isLoading || isLoadingTeams}
            {...props}
            {...results}
          />
        )}
      </TeamKeyTransactionManager.Consumer>
    </TeamKeyTransactionManager.Provider>
  );
}
