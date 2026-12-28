import {Tag} from '@sentry/scraps/badge';
import {InfoText} from '@sentry/scraps/info';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {Text} from '@sentry/scraps/text';

import {t, tn} from 'sentry/locale';
import {formatPercentage} from 'sentry/utils/number/formatPercentage';
import {getConversationHref} from 'sentry/utils/url/conversationPathnames';
import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';
import * as qs from 'sentry/utils/url/qs';
import {useOrganization} from 'sentry/utils/useOrganization';

import type {SessionVerdict, VerdictEvidence} from './types';

/**
 * What local development's rule-based stand-ins for Seer's classifier models
 * write as a verdict's `classifier.model`.
 */
export const LOCAL_RULES_MODEL = 'local-rules';

/**
 * Says that a verdict came from local keyword and counting rules, not Seer's
 * models, so local screenshots are never mistaken for the real thing. Shown
 * only where the backend says so (`telemetry-classifiers.fake-inference.enabled`,
 * a dev-only option that can't be set in production).
 */
export function LocalRulesBadge({model}: {model: string | null | undefined}) {
  if (model !== LOCAL_RULES_MODEL) {
    return null;
  }
  return (
    <InfoText
      size="xs"
      variant="warning"
      title={t(
        'These verdicts come from local keyword and counting rules standing in for Seer’s classifier models in development. They are not Seer’s results.'
      )}
    >
      <Tag variant="warning" data-test-id="local-rules-badge">
        {t('Local rules')}
      </Tag>
    </InfoText>
  );
}

/**
 * A matched negative verdict marks the session; a positive one (praise) is
 * good news.
 */
export function isFlaggingVerdict(verdict: SessionVerdict) {
  return verdict.matched && verdict.polarity !== 'positive';
}

/**
 * The verdicts that matched, one per classifier, worst first.
 */
export function getMatchedVerdicts(verdicts: SessionVerdict[] = []) {
  const seen = new Set<string>();
  const matched = verdicts.filter(verdict => {
    if (!verdict.matched || seen.has(verdict.attribute)) {
      return false;
    }
    seen.add(verdict.attribute);
    return true;
  });
  return matched.sort(
    (a, b) => Number(isFlaggingVerdict(b)) - Number(isFlaggingVerdict(a))
  );
}

/**
 * The verdicts of a session, as chips: the classifiers that matched.
 */
export function ClassifierChips({
  verdicts,
  emptyLabel = '—',
}: {
  verdicts: SessionVerdict[] | undefined;
  emptyLabel?: string;
}) {
  const matched = getMatchedVerdicts(verdicts);
  if (matched.length === 0) {
    return <Text variant="muted">{emptyLabel}</Text>;
  }
  return (
    <Flex gap="xs" wrap="wrap" align="center" aria-label={t('Classifier verdicts')}>
      {matched.map(verdict => (
        <Tag
          key={verdict.attribute}
          variant={isFlaggingVerdict(verdict) ? 'warning' : 'success'}
          title={verdictTooltip(verdict)}
        >
          {verdict.label}
        </Tag>
      ))}
      <LocalRulesBadge model={matched[0]?.model} />
    </Flex>
  );
}

function verdictTooltip(verdict: SessionVerdict) {
  const probability =
    verdict.probability === null ? null : formatPercentage(verdict.probability);
  const excerpt =
    verdict.evidence?.kind === 'message' ? `“${verdict.evidence.excerpt}”` : null;
  return [probability && t('p = %s', probability), excerpt].filter(Boolean).join(' · ');
}

/**
 * One line on what a verdict is about.
 */
export function describeEvidence(evidence: VerdictEvidence | null): string | null {
  if (!evidence) {
    return null;
  }
  switch (evidence.kind) {
    case 'message':
      return `“${evidence.excerpt}”`;
    case 'tool_calls': {
      const calls = evidence.calls
        .map(call => `${call.tool || t('tool')} (${call.status || t('failed')})`)
        .join(', ');
      const more = evidence.total - evidence.calls.length;
      return more > 0
        ? `${tn('%s failed tool call', '%s failed tool calls', evidence.total)}: ${calls}, +${more}`
        : `${tn('%s failed tool call', '%s failed tool calls', evidence.total)}: ${calls}`;
    }
    default:
      return t('The whole conversation');
  }
}

/**
 * A verdict in full: label, probability against its threshold, the evidence, and
 * links to its conversation and trace.
 */
export function VerdictDetail({
  verdict,
  showLabel = true,
}: {
  verdict: SessionVerdict;
  showLabel?: boolean;
}) {
  const organization = useOrganization();
  const evidence = describeEvidence(verdict.evidence);
  const flagging = isFlaggingVerdict(verdict);

  return (
    <Stack gap="2xs" minWidth="0" data-test-id="classifier-verdict">
      <Flex gap="sm" align="center" wrap="wrap">
        {showLabel && (
          <Tag variant={flagging ? 'warning' : verdict.matched ? 'success' : 'muted'}>
            {verdict.label}
          </Tag>
        )}
        <Text size="sm" bold={verdict.matched}>
          {verdict.matched ? t('Matched') : t('Not matched')}
        </Text>
        {verdict.probability !== null && (
          <Text size="sm" variant="muted" tabular>
            {verdict.threshold === null
              ? t('p = %s', formatPercentage(verdict.probability))
              : t(
                  'p = %s (threshold %s)',
                  formatPercentage(verdict.probability),
                  formatPercentage(verdict.threshold)
                )}
          </Text>
        )}
        <LocalRulesBadge model={verdict.model} />
        {verdict.conversationId && (
          <Link
            to={getConversationHref(
              {id: verdict.conversationId},
              organization.slug,
              'session-telemetry'
            )}
          >
            <Text size="sm">{t('Conversation')}</Text>
          </Link>
        )}
        {verdict.traceId && verdict.timestamp && (
          <Link to={verdictTraceUrl(organization.slug, verdict)}>
            <Text size="sm">{t('Trace')}</Text>
          </Link>
        )}
      </Flex>
      {verdict.matched && evidence && (
        <Text size="sm" variant="muted" ellipsis title={evidence}>
          {evidence}
        </Text>
      )}
    </Stack>
  );
}

/**
 * The trace the verdict's span is in, opened on that span.
 */
function verdictTraceUrl(organizationSlug: string, verdict: SessionVerdict) {
  const query = {
    timestamp: new Date(verdict.timestamp ?? 0).getTime() / 1000,
    ...(verdict.spanId ? {node: `span-${verdict.spanId}`} : {}),
  };
  return normalizeUrl(
    `/organizations/${organizationSlug}/explore/traces/trace/${verdict.traceId}/?${qs.stringify(query)}`
  );
}

/**
 * A verdict from a timeline item's summary (`classifier.*` attributes).
 */
export function verdictFromSummary(
  summary: Record<string, unknown>,
  traceId: string,
  timestamp: string
): SessionVerdict | null {
  const text = (key: string) => {
    const value = summary[key];
    return typeof value === 'string' && value ? value : null;
  };
  const number = (key: string) => {
    const value = summary[key];
    return typeof value === 'number' ? value : null;
  };
  const attribute = text('classifier.name');
  if (!attribute) {
    return null;
  }
  let evidence: VerdictEvidence | null = null;
  const rawEvidence = text('classifier.evidence');
  if (rawEvidence) {
    try {
      evidence = JSON.parse(rawEvidence);
    } catch {
      evidence = null;
    }
  }
  return {
    attribute,
    label: text('classifier.label') ?? attribute,
    matched: text('classifier.matched') === 'true',
    probability: number('classifier.probability'),
    threshold: number('classifier.threshold'),
    polarity: text('classifier.polarity') ?? 'negative',
    model: text('classifier.model'),
    conversationId: text('gen_ai.conversation.id'),
    spanId: text('classifier.span_id'),
    traceId,
    timestamp,
    evidence,
  };
}
