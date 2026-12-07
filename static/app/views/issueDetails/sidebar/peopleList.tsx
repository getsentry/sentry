import {TeamAvatar, UserAvatar} from '@sentry/scraps/avatar';
import {Grid, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {TimeSince} from 'sentry/components/timeSince';
import {t, tn} from 'sentry/locale';
import type {Team} from 'sentry/types/organization';
import type {User} from 'sentry/types/user';

export interface PeopleListProps {
  participating: User[];
  teams: Team[];
  viewers: User[];
}

export function PeopleList({participating, teams, viewers}: PeopleListProps) {
  const groups = [
    {label: t('Participating'), users: participating, teams, showLastViewed: false},
    {label: t('Viewers'), users: viewers, teams: [], showLastViewed: true},
  ].filter(group => group.users.length || group.teams.length);

  return (
    <Stack
      width="min(280px, calc(100vw - 32px))"
      // Leave room for the trigger and its offset when it is halfway down the screen.
      maxHeight="min(400px, calc(50dvh - 48px))"
      overflowY="auto"
      overscrollBehavior="contain"
    >
      {groups.map((group, index) => (
        <Stack
          as="section"
          aria-label={group.label}
          key={group.label}
          padding="lg"
          gap="md"
          borderTopColor={index > 0 ? 'primary' : undefined}
        >
          <Text size="sm" variant="muted">
            {group.label}
          </Text>
          {group.teams.map(team => (
            <Grid
              key={team.id}
              align="center"
              columns="auto minmax(0, 1fr) auto"
              gap="md"
            >
              <TeamAvatar team={team} size={24} />
              <Text ellipsis>{`#${team.slug}`}</Text>
              <Text size="sm" variant="muted">
                {tn('%s member', '%s members', team.memberCount)}
              </Text>
            </Grid>
          ))}
          {group.users.map(user => (
            <Grid
              key={user.id}
              align="center"
              columns="auto minmax(0, 1fr) auto"
              gap="md"
            >
              <UserAvatar user={user} size={24} />
              <Text ellipsis>{user.name || user.email || user.username}</Text>
              {group.showLastViewed && user.lastSeen && (
                <Text size="sm" variant="muted" wrap="nowrap">
                  <TimeSince
                    date={user.lastSeen}
                    unitStyle="narrow"
                    tooltipPrefix={t('Last viewed')}
                  />
                </Text>
              )}
            </Grid>
          ))}
        </Stack>
      ))}
    </Stack>
  );
}
