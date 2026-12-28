import {Tag} from '@sentry/scraps/badge';
import {InfoText} from '@sentry/scraps/info';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {Pagination} from '@sentry/scraps/pagination';
import {Table} from '@sentry/scraps/table';
import {Text} from '@sentry/scraps/text';
import type {TagVariant} from '@sentry/scraps/theme';

import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {PerformanceDuration} from 'sentry/components/performanceDuration';
import {TableNoDataPanel} from 'sentry/components/tables/tableNoDataPanel';
import {TimeSince} from 'sentry/components/timeSince';
import {t, tn} from 'sentry/locale';
import {getPaginationProps} from 'sentry/utils/pagination';
import {getConversationHref} from 'sentry/utils/url/conversationPathnames';
import {useOrganization} from 'sentry/utils/useOrganization';
import {formatVersion} from 'sentry/utils/versions/formatVersion';
import {LLMCosts} from 'sentry/views/insights/pages/agents/components/llmCosts';

import {getSessionCost, useSessionCosts} from './api';
import {ClassifierChips} from './classifierVerdicts';
import type {SessionRow, SessionStatus} from './types';
import {getIssuePathname, getSessionTelemetryPathname, getUserPathname} from './urls';

const STATUS_VARIANTS: Record<SessionStatus, TagVariant> = {
  ok: 'success',
  exited: 'success',
  errored: 'warning',
  unhandled: 'warning',
  abnormal: 'danger',
  crashed: 'danger',
};

const COLUMNS = [
  {key: 'session', width: 'minmax(140px, 1.5fr)'},
  {key: 'status', width: 'max-content'},
  {key: 'user', width: 'minmax(80px, 1fr)'},
  {key: 'release', width: 'minmax(80px, 1fr)'},
  {key: 'duration', width: 'max-content'},
  {key: 'errors', width: 'max-content'},
  {key: 'conversations', width: 'minmax(110px, 1fr)'},
  {key: 'classifiers', width: 'minmax(140px, 1.5fr)'},
  {key: 'cost', width: 'max-content'},
  {key: 'started', width: 'max-content'},
];

/**
 * Sessions show at most this many conversation links, then "+N".
 */
const MAX_CONVERSATION_LINKS = 2;

interface SessionsTableProps {
  error: Error | null;
  isPending: boolean;
  onCursor: (cursor: string | undefined) => void;
  pageLinks: string | undefined;
  sessions: SessionRow[];
}

export function SessionsTable({
  sessions,
  isPending,
  error,
  pageLinks,
  onCursor,
}: SessionsTableProps) {
  const {costs} = useSessionCosts(sessions.map(session => session.sessionId));

  if (isPending) {
    return <LoadingIndicator />;
  }
  if (error) {
    return <Text variant="danger">{t('Could not load the sessions.')}</Text>;
  }

  return (
    <Stack gap="md">
      <Table columns={COLUMNS} scrollable data-test-id="sessions-table">
        <Table.HeaderRow>
          <Table.HeaderCell>{t('Session')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Status')}</Table.HeaderCell>
          <Table.HeaderCell>{t('User')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Release')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Duration')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Errors')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Conversations')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Classifiers')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Cost')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Started')}</Table.HeaderCell>
        </Table.HeaderRow>
        {sessions.length === 0 ? (
          <TableNoDataPanel />
        ) : (
          sessions.map(session => (
            <SessionTableRow
              key={session.sessionId}
              session={session}
              cost={getSessionCost(costs, session.sessionId)}
            />
          ))
        )}
      </Table>
      <Pagination
        {...getPaginationProps(pageLinks)}
        onCursor={cursor => onCursor(cursor)}
      />
    </Stack>
  );
}

function SessionTableRow({session, cost}: {cost: number | null; session: SessionRow}) {
  const organization = useOrganization();
  const userLabel = session.user?.email ?? session.user?.username ?? session.user?.id;

  return (
    <Table.Row data-test-id="sessions-table-row">
      <Table.RowCell>
        <Stack gap="xs" minWidth="0">
          <Link
            to={getSessionTelemetryPathname(organization.slug, session.sessionId)}
            aria-label={t('Session %s', session.sessionId)}
          >
            <Text monospace ellipsis>
              {session.sessionId.slice(0, 8)}
            </Text>
          </Link>
          <Text size="xs" variant="muted" ellipsis>
            {[
              session.lifecycle,
              session.osName,
              session.browserName,
              session.mcpClientName,
            ]
              .filter(Boolean)
              .join(' · ')}
          </Text>
        </Stack>
      </Table.RowCell>
      <Table.RowCell>
        <Tag variant={STATUS_VARIANTS[session.status] ?? 'muted'}>{session.status}</Tag>
      </Table.RowCell>
      <Table.RowCell>
        {session.user?.id ? (
          <Link to={getUserPathname(organization.slug, session.user.id)}>
            <Text ellipsis>{userLabel}</Text>
          </Link>
        ) : (
          <Text variant="muted">—</Text>
        )}
      </Table.RowCell>
      <Table.RowCell>
        {session.release ? (
          <Text ellipsis title={session.release}>
            {formatVersion(session.release)}
          </Text>
        ) : (
          <Text variant="muted">—</Text>
        )}
      </Table.RowCell>
      <Table.RowCell>
        {session.duration === null ? (
          <Text variant="muted">—</Text>
        ) : (
          <PerformanceDuration seconds={session.duration} abbreviation />
        )}
      </Table.RowCell>
      <Table.RowCell>
        <ErrorsCell session={session} />
      </Table.RowCell>
      <Table.RowCell>
        <ConversationsCell session={session} />
      </Table.RowCell>
      <Table.RowCell>
        <ClassifierChips verdicts={session.classifiers} />
      </Table.RowCell>
      <Table.RowCell>
        {session.conversationIds.length === 0 && cost === null ? (
          <Text variant="muted">—</Text>
        ) : (
          <LLMCosts cost={cost} />
        )}
      </Table.RowCell>
      <Table.RowCell>
        <TimeSince date={session.startedAt} />
      </Table.RowCell>
    </Table.Row>
  );
}

function ErrorsCell({session}: {session: SessionRow}) {
  const organization = useOrganization();
  if (session.errors === 0 && session.issueIds.length === 0) {
    return <Text variant="muted">0</Text>;
  }
  const [firstIssue] = session.issueIds;
  const count = Math.max(session.errors, session.errorEventCount);
  if (firstIssue === undefined) {
    return <Text variant="danger">{count}</Text>;
  }
  return (
    <Link
      to={getIssuePathname(organization.slug, firstIssue)}
      aria-label={tn(
        '%s error, %s issue',
        '%s errors, %s issues',
        count,
        session.issueIds.length
      )}
    >
      <Text variant="danger">{count}</Text>
    </Link>
  );
}

function ConversationsCell({session}: {session: SessionRow}) {
  const organization = useOrganization();
  const {conversationIds} = session;
  if (conversationIds.length === 0) {
    return <Text variant="muted">—</Text>;
  }
  const shown = conversationIds.slice(0, MAX_CONVERSATION_LINKS);
  const rest = conversationIds.length - shown.length;
  return (
    <Flex gap="xs" wrap="wrap" align="center">
      {shown.map(conversationId => (
        <Link
          key={conversationId}
          to={getConversationHref(
            {
              id: conversationId,
              start: session.startedAt,
              end: session.lastSeenAt,
              projects: [session.projectId],
            },
            organization.slug,
            'sessions-table'
          )}
        >
          <Text monospace size="sm">
            {conversationId.slice(0, 8)}
          </Text>
        </Link>
      ))}
      {rest > 0 && (
        <InfoText
          size="sm"
          title={conversationIds.slice(MAX_CONVERSATION_LINKS).join(', ')}
        >
          {t('+%s', rest)}
        </InfoText>
      )}
    </Flex>
  );
}
