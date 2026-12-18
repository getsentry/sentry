import {css} from '@emotion/react';

import {UserAvatar} from '@sentry/scraps/avatar';
import {Grid, Stack} from '@sentry/scraps/layout';
import {Heading, Text} from '@sentry/scraps/text';

import {TimeSince} from 'sentry/components/timeSince';
import {t} from 'sentry/locale';
import type {User} from 'sentry/types/user';

export interface PeopleListProps {
  participating: User[];
  viewers: User[];
}

export function PeopleList({participating, viewers}: PeopleListProps) {
  const groups = [
    {label: t('Participating'), users: participating, showLastViewed: false},
    {label: t('Viewers'), users: viewers, showLastViewed: true},
  ].filter(group => group.users.length > 0);

  return (
    <Stack
      gap="lg"
      maxHeight="min(400px, 60vh)"
      overflowY="auto"
      // oxlint-disable-next-line react/todo
      css={theme => css`
        margin-inline: -${theme.space.xl};
      `}
    >
      {groups.map((group, index) => (
        <Stack
          as="section"
          aria-label={group.label}
          key={group.label}
          padding="0 xl"
          paddingTop={index > 0 ? 'lg' : undefined}
          gap="md"
          borderTopColor={index > 0 ? 'primary' : undefined}
        >
          <Heading as="h3" size="sm">
            {group.label}
          </Heading>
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
