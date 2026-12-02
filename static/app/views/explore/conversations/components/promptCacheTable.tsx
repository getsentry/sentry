import {Alert} from '@sentry/scraps/alert';
import {InfoText, InfoTip} from '@sentry/scraps/info';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import type {TableColumnConfig} from '@sentry/scraps/table';
import {Text} from '@sentry/scraps/text';

import {SimpleTable} from 'sentry/components/tables/simpleTable';
import {t, tct, tn} from 'sentry/locale';
import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';
import {useOrganization} from 'sentry/utils/useOrganization';
import {
  usePromptCache,
  type PromptCacheRow,
} from 'sentry/views/explore/conversations/hooks/usePromptCache';
import {
  CONVERSATIONS_DETAIL_SUB_PATH,
  EXPLORE_AGENTS_SUB_PATH,
} from 'sentry/views/explore/conversations/settings';
import {getConversationDisplayId} from 'sentry/views/explore/conversations/utils/conversationDisplayId';
import {ModelName} from 'sentry/views/insights/pages/agents/components/modelName';
import {formatLLMCosts} from 'sentry/views/insights/pages/agents/utils/formatLLMCosts';

const COLUMNS: TableColumnConfig[] = [
  {key: 'model', width: 'minmax(170px, 2fr)'},
  {key: 'agent', width: 'minmax(100px, 1fr)'},
  {key: 'callSite', width: 'minmax(140px, 2fr)'},
  {key: 'rewrites', width: 'minmax(130px, 1fr)'},
  {key: 'waste', width: 'minmax(130px, 1fr)'},
  {key: 'warming', width: 'minmax(140px, 1fr)'},
  {key: 'extendedTtl', width: 'minmax(160px, 1fr)'},
  {key: 'conversations', width: 'minmax(150px, 1.5fr)'},
];

function formatTtl(seconds: number | null) {
  if (seconds === null) {
    return null;
  }
  return seconds >= 3600
    ? tn('%s hour', '%s hours', seconds / 3600)
    : tn('%s minute', '%s minutes', seconds / 60);
}

function CallSite({callSite}: {callSite: PromptCacheRow['callSite']}) {
  if (!callSite) {
    return <Text variant="muted">{t('(not recorded)')}</Text>;
  }
  const label = [callSite.filePath, callSite.function].filter(Boolean).join(' in ');
  return (
    <InfoText title={label} mode="overflowOnly" monospace size="sm">
      {label}
    </InfoText>
  );
}

function Rewrites({row}: {row: PromptCacheRow}) {
  return (
    <Stack gap="2xs">
      <Text>{tn('%s expired', '%s expired', row.expiredRewrites)}</Text>
      {row.prefixChanges > 0 && (
        <Text size="sm" variant="muted">
          {tn('%s prefix change', '%s prefix changes', row.prefixChanges)}
        </Text>
      )}
    </Stack>
  );
}

function Cost({monthly, sampled}: {monthly: number; sampled: number}) {
  if (sampled <= 0) {
    return <Text variant="muted">{'\u2014'}</Text>;
  }
  return (
    <Stack gap="2xs" align="end">
      <Text tabular>{formatLLMCosts(monthly)}</Text>
      <Text size="sm" variant="muted" tabular>
        {tct('[cost] sampled', {cost: formatLLMCosts(sampled)})}
      </Text>
    </Stack>
  );
}

function WorstConversations({row}: {row: PromptCacheRow}) {
  const organization = useOrganization();
  return (
    <Stack gap="2xs">
      {row.topConversations.map(conversation => {
        const query = new URLSearchParams({referrer: 'prompt-cache-table'});
        if (conversation.projectId !== null) {
          query.set('project', String(conversation.projectId));
        }
        const to = normalizeUrl(
          `/organizations/${organization.slug}/explore/${EXPLORE_AGENTS_SUB_PATH}/${CONVERSATIONS_DETAIL_SUB_PATH}/${encodeURIComponent(conversation.conversationId)}/?${query.toString()}`
        );
        return (
          <Flex key={conversation.conversationId} gap="sm" align="center">
            <Link to={to}>
              <Text ellipsis monospace size="sm">
                {getConversationDisplayId(conversation.conversationId)}
              </Text>
            </Link>
            <Text size="sm" variant="muted" tabular>
              {formatLLMCosts(conversation.wastedUsd)}
            </Text>
          </Flex>
        );
      })}
    </Stack>
  );
}

export function PromptCacheTable() {
  const {data, isPending, isError} = usePromptCache();
  const rows = data?.data ?? [];
  const meta = data?.meta;

  return (
    <Stack gap="md">
      {meta?.truncated && (
        <Alert variant="info">
          {t(
            'Some conversations had more LLM calls than one request reads, so these figures undercount their waste.'
          )}
        </Alert>
      )}
      <SimpleTable
        columns={COLUMNS}
        header={
          <SimpleTable.HeaderRow>
            <SimpleTable.HeaderCell>{t('Model')}</SimpleTable.HeaderCell>
            <SimpleTable.HeaderCell>{t('Agent')}</SimpleTable.HeaderCell>
            <SimpleTable.HeaderCell>{t('Call Site')}</SimpleTable.HeaderCell>
            <SimpleTable.HeaderCell>
              <Flex gap="xs" align="center">
                {t('Rewrites')}
                <InfoTip
                  size="xs"
                  title={t(
                    'Expired: the next call came after the cache lifetime and wrote most of the prompt prefix again. Prefix change: a large rewrite inside the lifetime, which keeping the cache warm cannot fix.'
                  )}
                />
              </Flex>
            </SimpleTable.HeaderCell>
            <SimpleTable.HeaderCell align="right">
              <Flex gap="xs" align="center">
                {t('Waste / mo')}
                <InfoTip
                  size="xs"
                  title={t(
                    'What rewritten prefixes cost over reading them from cache, scaled from the sampled conversations to a month of this group’s traffic.'
                  )}
                />
              </Flex>
            </SimpleTable.HeaderCell>
            <SimpleTable.HeaderCell align="right">
              <Flex gap="xs" align="center">
                {t('Warming / mo')}
                <InfoTip
                  size="xs"
                  title={t(
                    'What re-reading the prefix just before the cache lifetime ends would save on expired rewrites, after the cost of those reads. Gaps over 2 hours are not counted.'
                  )}
                />
              </Flex>
            </SimpleTable.HeaderCell>
            <SimpleTable.HeaderCell align="right">
              <Flex gap="xs" align="center">
                {t('Longer TTL / mo')}
                <InfoTip
                  size="xs"
                  title={t(
                    'What a longer cache lifetime (1 hour for Anthropic, 12 hours for OpenAI) would save on expired rewrites, after its higher price on every write.'
                  )}
                />
              </Flex>
            </SimpleTable.HeaderCell>
            <SimpleTable.HeaderCell>{t('Conversations')}</SimpleTable.HeaderCell>
          </SimpleTable.HeaderRow>
        }
      >
        {isPending && <SimpleTable.Loading />}
        {isError && <SimpleTable.Error />}
        {!isPending && !isError && rows.length === 0 && (
          <SimpleTable.Empty>
            {t('No prompt cache rewrites found in the sampled conversations.')}
          </SimpleTable.Empty>
        )}
        {rows.map(row => (
          <SimpleTable.Row
            key={[
              row.provider,
              row.model,
              row.agent,
              row.callSite?.filePath,
              row.callSite?.function,
            ].join('\u0000')}
          >
            <SimpleTable.RowCell>
              <Stack gap="2xs" minWidth="0">
                <ModelName modelId={row.model} />
                {row.ttlSeconds !== null && (
                  <Text size="sm" variant="muted">
                    {tct('[ttl] cache lifetime', {ttl: formatTtl(row.ttlSeconds)})}
                  </Text>
                )}
              </Stack>
            </SimpleTable.RowCell>
            <SimpleTable.RowCell>
              {row.agent ? (
                <Text ellipsis>{row.agent}</Text>
              ) : (
                <Text variant="muted">{t('(no agent)')}</Text>
              )}
            </SimpleTable.RowCell>
            <SimpleTable.RowCell>
              <CallSite callSite={row.callSite} />
            </SimpleTable.RowCell>
            <SimpleTable.RowCell>
              <Rewrites row={row} />
            </SimpleTable.RowCell>
            <SimpleTable.RowCell justify="end">
              <Cost monthly={row.monthlyWastedUsd} sampled={row.wastedUsd} />
            </SimpleTable.RowCell>
            <SimpleTable.RowCell justify="end">
              <Cost
                monthly={row.monthlyWarmingSavingsUsd}
                sampled={row.warmingSavingsUsd}
              />
            </SimpleTable.RowCell>
            <SimpleTable.RowCell justify="end">
              <Cost
                monthly={row.monthlyExtendedTtlSavingsUsd}
                sampled={row.extendedTtlSavingsUsd}
              />
            </SimpleTable.RowCell>
            <SimpleTable.RowCell>
              <WorstConversations row={row} />
            </SimpleTable.RowCell>
          </SimpleTable.Row>
        ))}
      </SimpleTable>
      {meta && meta.sampledConversations > 0 && (
        <Text size="sm" variant="muted">
          {tct(
            'Estimated from the LLM calls of the [conversations] conversations with the most input tokens in the selected range.',
            {conversations: meta.sampledConversations}
          )}{' '}
          {meta.unsupportedCalls > 0 &&
            tn(
              '%s call from a provider without a reliable cache lifetime was skipped.',
              '%s calls from providers without a reliable cache lifetime were skipped.',
              meta.unsupportedCalls
            )}
        </Text>
      )}
    </Stack>
  );
}
