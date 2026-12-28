import {useQuery} from '@tanstack/react-query';

import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {Table} from '@sentry/scraps/table';
import {Text} from '@sentry/scraps/text';

import {normalizeDateTimeParams} from 'sentry/components/pageFilters/parse';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {TimeSince} from 'sentry/components/timeSince';
import {t, tn} from 'sentry/locale';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {useOrganization} from 'sentry/utils/useOrganization';
import {
  LocalRulesBadge,
  VerdictDetail,
} from 'sentry/views/explore/sessions/classifierVerdicts';
import type {SessionVerdict} from 'sentry/views/explore/sessions/types';
import {getSessionTelemetryPathname} from 'sentry/views/explore/sessions/urls';

/**
 * A verdict about one of the user's sessions.
 */
export interface UserVerdict extends SessionVerdict {
  release: string | null;
  sessionId: string | null;
}

export interface UserClassifierSummary {
  attribute: string;
  label: string;
  /**
   * Of the user's sessions the classifier looked at, how many it matched.
   */
  matched: number;
  polarity: string;
  sessions: number;
}

export interface UserClassifiers {
  /**
   * `local-rules` when a verdict came from local development's rule-based
   * stand-ins.
   */
  models: string[];
  summary: UserClassifierSummary[];
  verdicts: UserVerdict[];
}

export function useUserClassifiers(userId: string) {
  const organization = useOrganization();
  const {selection, isReady} = usePageFilters();
  return useQuery({
    ...apiOptions.as<UserClassifiers>()(
      '/organizations/$organizationIdOrSlug/sessions-v2/users/$userId/classifiers/',
      {
        path: {organizationIdOrSlug: organization.slug, userId},
        query: {
          project: selection.projects,
          environment: selection.environments,
          ...normalizeDateTimeParams(selection.datetime),
        },
        staleTime: 30_000,
      }
    ),
    enabled: isReady,
  });
}

const COLUMNS = [
  {key: 'when', width: '120px'},
  {key: 'verdict', width: 'minmax(280px, 1fr)'},
  {key: 'session', width: '140px'},
];

/**
 * A user's classifier history across their sessions: per classifier how often
 * it matched them, then each verdict, newest first, with its evidence.
 */
export function UserClassifierHistory({userId}: {userId: string}) {
  const organization = useOrganization();
  const {data, isPending, error} = useUserClassifiers(userId);
  const verdicts = data?.verdicts ?? [];

  return (
    <Stack gap="lg" data-test-id="user-classifiers">
      {data && data.summary.length > 0 && (
        <Flex gap="sm" wrap="wrap" align="center">
          {data.summary.map(summary => (
            <Container
              key={summary.attribute}
              padding="sm md"
              radius="md"
              borderColor="primary"
              background="primary"
            >
              <Stack gap="2xs">
                <Text size="sm" bold>
                  {summary.label}
                </Text>
                <Text
                  size="sm"
                  tabular
                  variant={
                    summary.matched > 0 && summary.polarity !== 'positive'
                      ? 'warning'
                      : 'muted'
                  }
                >
                  {tn(
                    // Use sprintf argument swapping since the plural count must come first.
                    'matched %2$s of %1$s session',
                    'matched %2$s of %1$s sessions',
                    summary.sessions,
                    summary.matched
                  )}
                </Text>
              </Stack>
            </Container>
          ))}
          {data.models.map(model => (
            <LocalRulesBadge key={model} model={model} />
          ))}
        </Flex>
      )}
      <Table
        columns={COLUMNS}
        header={
          <Table.HeaderRow>
            <Table.HeaderCell>{t('When')}</Table.HeaderCell>
            <Table.HeaderCell>{t('Verdict')}</Table.HeaderCell>
            <Table.HeaderCell>{t('Session')}</Table.HeaderCell>
          </Table.HeaderRow>
        }
      >
        {isPending ? (
          <Table.Loading />
        ) : error ? (
          <Table.Error message={t("Could not load this user's classifier history.")} />
        ) : verdicts.length === 0 ? (
          <Table.Empty>
            <Text variant="muted">
              {t('No classifier looked at this user’s conversations in this range.')}
            </Text>
          </Table.Empty>
        ) : (
          verdicts.map((verdict, index) => (
            <Table.Row key={`${verdict.sessionId}-${verdict.attribute}-${index}`}>
              <Table.RowCell>
                <Text size="sm">
                  {verdict.timestamp ? <TimeSince date={verdict.timestamp} /> : '—'}
                </Text>
              </Table.RowCell>
              <Table.RowCell>
                <VerdictDetail verdict={verdict} />
              </Table.RowCell>
              <Table.RowCell>
                <Stack gap="2xs">
                  {verdict.sessionId && (
                    <Link
                      to={getSessionTelemetryPathname(
                        organization.slug,
                        verdict.sessionId
                      )}
                    >
                      <Text size="sm" monospace>
                        {verdict.sessionId.slice(0, 8)}
                      </Text>
                    </Link>
                  )}
                  {verdict.release && (
                    <Text size="xs" variant="muted" ellipsis>
                      {verdict.release}
                    </Text>
                  )}
                </Stack>
              </Table.RowCell>
            </Table.Row>
          ))
        )}
      </Table>
    </Stack>
  );
}
