import {useMemo} from 'react';

import {Button} from '@sentry/scraps/button';
import {Table} from '@sentry/scraps/table';

import {openCreateTeamModal} from 'sentry/actionCreators/modal';
import {IdBadge} from 'sentry/components/idBadge';
import {InteractionStateLayer} from 'sentry/components/interactionStateLayer/interactionStateLayer';
import {Placeholder} from 'sentry/components/placeholder';
import {t, tct, tn} from 'sentry/locale';
import type {Organization, Team} from 'sentry/types/organization';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useProjects} from 'sentry/utils/useProjects';

import {useLeaveTeam} from './hooks/useLeaveTeam';
import {hasOrgRoleOverwrite, RoleOverwritePanelAlert} from './roleOverwriteWarning';
import {TeamProjectsCell} from './teamProjectsCell';
import {TeamLink, TeamsTable} from './teamsTableStyles';
import {getButtonHelpText} from './utils';

interface YourTeamsTableProps {
  allTeamsCount: number;
  canCreateTeams: boolean;
  hasSearch: boolean;
  isLoading: boolean;
  teams: Team[];
}

function YourTeamsEmptyState({
  allTeamsCount,
  canCreateTeams,
  hasSearch,
  organization,
}: {
  allTeamsCount: number;
  canCreateTeams: boolean;
  hasSearch: boolean;
  organization: Organization;
}) {
  if (hasSearch) {
    return <Table.Empty>{t('No teams match your search.')}</Table.Empty>;
  }

  if (allTeamsCount === 0) {
    return (
      <Table.Empty>
        <div>
          {t('No teams have been created yet.')}{' '}
          {canCreateTeams &&
            tct('Get started by [link:creating your first team].', {
              link: (
                <Button
                  variant="link"
                  onClick={() => openCreateTeamModal({organization})}
                  aria-label={t('Create team')}
                />
              ),
            })}
        </div>
      </Table.Empty>
    );
  }

  return (
    <Table.Empty>
      <div>
        {t("You haven't joined any teams yet.")}{' '}
        {canCreateTeams &&
          tct('You can always [link:create one].', {
            link: (
              <Button
                variant="link"
                onClick={() => openCreateTeamModal({organization})}
                aria-label={t('Create team')}
              />
            ),
          })}
      </div>
    </Table.Empty>
  );
}

export function YourTeamsTable({
  teams,
  isLoading,
  canCreateTeams,
  hasSearch,
  allTeamsCount,
}: YourTeamsTableProps) {
  const organization = useOrganization();
  const {orgRole, orgRoleList, teamRoleList} = organization;
  const {projects} = useProjects();

  return (
    <TeamsTable
      header={
        <Table.HeaderRow>
          <Table.HeaderCell>{t('Your Teams')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Role')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Projects')}</Table.HeaderCell>
          <Table.HeaderCell />
        </Table.HeaderRow>
      }
    >
      {hasOrgRoleOverwrite({orgRole, orgRoleList, teamRoleList}) && (
        <Table.FullWidthRow>
          <RoleOverwritePanelAlert
            orgRole={orgRole}
            orgRoleList={orgRoleList}
            teamRoleList={teamRoleList}
            isSelf
          />
        </Table.FullWidthRow>
      )}
      {isLoading ? (
        Array.from({length: 3}).map((_, i) => (
          <Table.Row key={i}>
            <Table.RowCell>
              <Placeholder height="36px" width="180px" />
            </Table.RowCell>
            <Table.RowCell>
              <Placeholder height="20px" width="60px" />
            </Table.RowCell>
            <Table.RowCell>
              <Placeholder height="20px" width="80px" />
            </Table.RowCell>
            <Table.RowCell padding="lg xl lg 0">
              <Placeholder height="32px" width="100px" />
            </Table.RowCell>
          </Table.Row>
        ))
      ) : teams.length === 0 ? (
        <YourTeamsEmptyState
          allTeamsCount={allTeamsCount}
          canCreateTeams={canCreateTeams}
          hasSearch={hasSearch}
          organization={organization}
        />
      ) : (
        teams.map(team => <YourTeamRow key={team.slug} team={team} projects={projects} />)
      )}
    </TeamsTable>
  );
}

function YourTeamRow({
  team,
  projects,
}: {
  projects: ReturnType<typeof useProjects>['projects'];
  team: Team;
}) {
  const organization = useOrganization();
  const {mutate: leaveTeam, isPending} = useLeaveTeam({organization, team});

  const teamRoleName = useMemo(() => {
    return organization.teamRoleList.find(r => r.id === team.teamRole)?.name;
  }, [organization.teamRoleList, team.teamRole]);

  const teamProjects = useMemo(() => {
    return projects.filter(p => p.teams.some(tm => tm.slug === team.slug));
  }, [projects, team.slug]);

  const isIdpProvisioned = team.flags['idp:provisioned'];
  const buttonHelpText = getButtonHelpText(isIdpProvisioned);
  const canViewTeam = team.hasAccess;

  const badge = (
    <IdBadge
      team={team}
      avatarSize={36}
      description={tn('%s Member', '%s Members', team.memberCount)}
    />
  );

  return (
    <Table.Row>
      {canViewTeam && <InteractionStateLayer as="td" />}
      <Table.RowCell>
        {canViewTeam ? (
          <TeamLink
            data-test-id="team-link"
            to={`/settings/${organization.slug}/teams/${team.slug}/`}
          >
            {badge}
          </TeamLink>
        ) : (
          badge
        )}
      </Table.RowCell>
      <Table.RowCell>{teamRoleName ?? null}</Table.RowCell>
      <Table.RowCell>
        <TeamProjectsCell
          projects={teamProjects}
          teamProjectsUrl={`/settings/${organization.slug}/teams/${team.slug}/projects/`}
        />
      </Table.RowCell>
      <Table.RowCell justify="end" padding="lg xl lg 0">
        {isPending ? (
          <Button size={{zero: 'xs', xl: 'sm'}} disabled>
            {'\u2026'}
          </Button>
        ) : (
          <Button
            aria-label={t('Leave Team')}
            size={{zero: 'xs', xl: 'sm'}}
            onClick={() => leaveTeam()}
            disabled={isIdpProvisioned}
            tooltipProps={{title: buttonHelpText}}
          >
            {t('Leave Team')}
          </Button>
        )}
      </Table.RowCell>
    </Table.Row>
  );
}
