import {useMemo} from 'react';

import {Button} from '@sentry/scraps/button';
import {InfoText} from '@sentry/scraps/info';
import {Flex, useResponsivePropValue} from '@sentry/scraps/layout';
import {Table} from '@sentry/scraps/table';

import {openCreateTeamModal} from 'sentry/actionCreators/modal';
import {IdBadge} from 'sentry/components/idBadge';
import {InteractionStateLayer} from 'sentry/components/interactionStateLayer/interactionStateLayer';
import {t, tn} from 'sentry/locale';
import type {Organization, Team} from 'sentry/types/organization';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useProjects} from 'sentry/utils/useProjects';

import {useJoinTeam} from './hooks/useJoinTeam';
import {useRequestTeamAccess} from './hooks/useRequestTeamAccess';
import {TeamProjectsCell} from './teamProjectsCell';
import {TeamLink, TeamsTable} from './teamsTableStyles';
import {getButtonHelpText} from './utils';

interface OtherTeamsTableProps {
  allTeamsCount: number;
  canCreateTeams: boolean;
  hasSearch: boolean;
  openMembership: boolean;
  teams: Team[];
}

function OtherTeamsEmptyState({
  canCreateTeams,
  hasSearch,
  organization,
}: {
  canCreateTeams: boolean;
  hasSearch: boolean;
  organization: Organization;
}) {
  if (hasSearch) {
    return <Table.Empty>{t('No teams match your search.')}</Table.Empty>;
  }

  // User is a member of all teams
  return (
    <Table.Empty>
      <Flex gap="sm">
        {t("You're a member of all teams.")}
        {canCreateTeams && (
          <Button variant="link" onClick={() => openCreateTeamModal({organization})}>
            {t('Create another team')}
          </Button>
        )}
      </Flex>
    </Table.Empty>
  );
}

export function OtherTeamsTable({
  teams,
  openMembership,
  canCreateTeams,
  hasSearch,
  allTeamsCount,
}: OtherTeamsTableProps) {
  const {projects} = useProjects();
  const organization = useOrganization();

  // Don't show this table if no teams exist at all (YourTeamsTable handles that message)
  if (allTeamsCount === 0 && !hasSearch) {
    return null;
  }

  return (
    <TeamsTable
      header={
        <Table.HeaderRow>
          <Table.HeaderCell>{t('Other Teams')}</Table.HeaderCell>
          <Table.HeaderCell />
          <Table.HeaderCell>{t('Projects')}</Table.HeaderCell>
          <Table.HeaderCell />
        </Table.HeaderRow>
      }
    >
      {teams.length === 0 ? (
        <OtherTeamsEmptyState
          canCreateTeams={canCreateTeams}
          hasSearch={hasSearch}
          organization={organization}
        />
      ) : (
        teams.map(team => (
          <OtherTeamRow
            key={team.slug}
            team={team}
            openMembership={openMembership}
            projects={projects}
          />
        ))
      )}
    </TeamsTable>
  );
}

interface OtherTeamRowProps {
  openMembership: boolean;
  projects: ReturnType<typeof useProjects>['projects'];
  team: Team;
}

function OtherTeamRow({team, openMembership, projects}: OtherTeamRowProps) {
  const organization = useOrganization();
  const isMobile = useResponsivePropValue({zero: true, xl: false});

  const {mutate: joinTeam, isPending: isJoinPending} = useJoinTeam({organization, team});
  const {mutate: requestAccess, isPending: isRequestPending} = useRequestTeamAccess({
    organization,
    team,
  });

  const teamProjects = useMemo(() => {
    return projects.filter(p => p.teams.some(tm => tm.slug === team.slug));
  }, [projects, team.slug]);

  const isIdpProvisioned = team.flags['idp:provisioned'];
  const buttonHelpText = getButtonHelpText(isIdpProvisioned);
  const canViewTeam = team.hasAccess;
  const isLoading = isJoinPending || isRequestPending;
  const actionSize = isMobile ? 'xs' : 'sm';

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
      <Table.RowCell>{null}</Table.RowCell>
      <Table.RowCell>
        <TeamProjectsCell
          projects={teamProjects}
          teamProjectsUrl={`/settings/${organization.slug}/teams/${team.slug}/projects/`}
        />
      </Table.RowCell>
      <Table.RowCell justify="end" padding="lg xl lg 0">
        <TeamAction
          isLoading={isLoading}
          isPending={team.isPending}
          openMembership={openMembership}
          isIdpProvisioned={isIdpProvisioned}
          buttonHelpText={buttonHelpText}
          actionSize={actionSize}
          onJoinTeam={joinTeam}
          onRequestAccess={requestAccess}
        />
      </Table.RowCell>
    </Table.Row>
  );
}

interface TeamActionProps {
  actionSize: 'xs' | 'sm';
  buttonHelpText: string | undefined;
  isIdpProvisioned: boolean;
  isLoading: boolean;
  isPending: boolean;
  onJoinTeam: () => void;
  onRequestAccess: () => void;
  openMembership: boolean;
}

function TeamAction({
  isLoading,
  isPending,
  openMembership,
  isIdpProvisioned,
  buttonHelpText,
  actionSize,
  onJoinTeam,
  onRequestAccess,
}: TeamActionProps) {
  if (isLoading) {
    return (
      <Button size={actionSize} disabled>
        {'\u2026'}
      </Button>
    );
  }

  if (isPending) {
    return (
      <InfoText
        variant="muted"
        wrap="nowrap"
        title={t(
          'Your request to join this team is being reviewed by organization owners'
        )}
      >
        {t('Request Pending')}
      </InfoText>
    );
  }

  if (openMembership) {
    return (
      <Button
        aria-label={t('Join Team')}
        size={actionSize}
        onClick={onJoinTeam}
        disabled={isIdpProvisioned}
        tooltipProps={{title: buttonHelpText}}
      >
        {t('Join Team')}
      </Button>
    );
  }

  return (
    <Button
      aria-label={t('Request Access')}
      size={actionSize}
      onClick={onRequestAccess}
      disabled={isIdpProvisioned}
      tooltipProps={{title: buttonHelpText}}
    >
      {t('Request Access')}
    </Button>
  );
}
