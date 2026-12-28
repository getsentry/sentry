import {IconCalendar} from '@sentry/icons/calendar';
import {IconUser} from '@sentry/icons/user';

import {EntityHeader} from '@sentry/scraps/entityHeader';
import type {EntityHeaderMetadataItemProps} from '@sentry/scraps/entityHeader';
import {Stack} from '@sentry/scraps/layout';

import * as Layout from 'sentry/components/layouts/thirds';
import {t} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';
import type {SessionRow} from 'sentry/views/explore/sessions/types';
import {getUserPathname} from 'sentry/views/explore/sessions/urls';
import {TopBar} from 'sentry/views/navigation/topBar';

import {
  normalizeSessionId,
  useConversationClassifiers,
  useMarkerHits,
  useReplayRageClicks,
  useSession,
} from './api';
import {getUsersPathname, USERS_TITLE, UsersPageFilters} from './common';
import {getSessionFlags, type SessionFlag} from './sessionFlags';
import {SessionTimeline} from './sessionTimeline';

/**
 * One session's telemetry: its state and flags, then everything carrying its
 * id, with links to its trace, replay and conversations.
 */
export function SessionPage({sessionId}: {sessionId: string}) {
  const organization = useOrganization();
  const {data: session, isPending} = useSession(sessionId);
  const flags = useSessionPageFlags(session ?? null);
  const userId = session?.user?.id;

  return (
    <Layout.Body>
      <TopBar.Slot
        name="breadcrumbs"
        title={{
          type: 'page-title',
          label: t('Session %s', sessionId.slice(0, 8)),
          labelTooltip: sessionId,
          trailingActions: {
            type: 'copy',
            text: sessionId,
            label: t('Copy session ID'),
            tooltip: t('Copy session ID'),
          },
        }}
        items={[
          {type: 'link', label: USERS_TITLE, to: getUsersPathname(organization.slug)},
          ...(userId
            ? [
                {
                  type: 'link' as const,
                  label: userId,
                  to: getUserPathname(organization.slug, userId),
                },
              ]
            : []),
        ]}
      />
      <Layout.Main width="full">
        <Stack gap="lg">
          <UsersPageFilters />
          <SessionHeader session={session ?? null} flags={flags} isLoading={isPending} />
          <SessionTimeline sessionId={sessionId} session={session} />
        </Stack>
      </Layout.Main>
    </Layout.Body>
  );
}

function useSessionPageFlags(session: SessionRow | null): SessionFlag[] {
  const sessionIds = session ? [session.sessionId] : [];
  const {hits} = useMarkerHits(sessionIds);
  const rageClicks = useReplayRageClicks(session?.replayId ? [session.replayId] : []);
  const classifiers = useConversationClassifiers(session?.conversationIds ?? []);
  if (!session) {
    return [];
  }
  return getSessionFlags({
    session,
    markers: hits.get(normalizeSessionId(session.sessionId)),
    rageClicks: session.replayId
      ? (rageClicks.get(session.replayId.replaceAll('-', '')) ?? 0)
      : 0,
    classifiers: session.conversationIds.flatMap(id => classifiers.get(id) ?? []),
  });
}

function SessionHeader({
  session,
  flags,
  isLoading,
}: {
  flags: SessionFlag[];
  isLoading: boolean;
  session: SessionRow | null;
}) {
  const organization = useOrganization();
  if (!isLoading && !session) {
    return null;
  }
  const user = session?.user;
  const userLabel = user?.email ?? user?.username ?? user?.id;
  const metadata: Array<EntityHeaderMetadataItemProps | null> = session
    ? [
        {
          type: 'date',
          label: t('Started'),
          date: session.startedAt,
          leadingGraphic: <IconCalendar size="md" variant="muted" />,
        },
        user?.id && userLabel
          ? {
              type: 'link',
              label: t('User'),
              value: userLabel,
              to: getUserPathname(organization.slug, user.id),
              leadingGraphic: <IconUser size="md" variant="muted" />,
            }
          : null,
        session.release
          ? {type: 'text', label: t('Release'), value: session.release}
          : null,
        flags.length > 0
          ? {
              type: 'list',
              label: t('Flags'),
              mode: 'full',
              items: flags.map(flag => ({
                type: 'text',
                key: flag.key,
                value: flag.label,
                variant:
                  flag.variant === 'danger' || flag.variant === 'warning'
                    ? flag.variant
                    : undefined,
              })),
            }
          : null,
      ]
    : [];

  return (
    <EntityHeader
      isLoading={isLoading}
      title={{
        type: 'text',
        label: t('Session'),
        value: session ? t('Session %s', session.status) : t('Session'),
      }}
      metadata={{label: t('Session details'), items: metadata}}
      stats={{
        label: t('Session stats'),
        items: session
          ? [
              {
                label: t('Errors'),
                value: Math.max(session.errors, session.errorEventCount),
              },
              {
                label: t('Duration'),
                value:
                  session.duration === null ? null : `${Math.round(session.duration)}s`,
              },
              {label: t('Conversations'), value: session.conversationIds.length},
            ]
          : [],
      }}
    />
  );
}
