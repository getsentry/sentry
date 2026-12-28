import {useQuery} from '@tanstack/react-query';

import {InfoText} from '@sentry/scraps/info';

import {t} from 'sentry/locale';
import type {Detector} from 'sentry/types/workflowEngine/detectors';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {formatPercentage} from 'sentry/utils/number/formatPercentage';
import {useOrganization} from 'sentry/utils/useOrganization';

/**
 * One release's (or release and cohort's) flag-on arm against its flag-off arm.
 * See `src/sentry/sessions_v2/flag_guardrail.py`.
 */
export interface GuardrailComparison {
  cohort: [string, string] | null;
  control: GuardrailArm;
  enoughSessions: boolean;
  excess: number;
  pValue: number | null;
  release: string;
  rolloutShare: number;
  significant: boolean;
  treatment: GuardrailArm;
  zScore: number | null;
}

export interface GuardrailArm {
  badShare: number;
  sessions: number;
  value: string;
}

export interface GuardrailRollback {
  automatic: boolean;
  /** Whether a token is stored; the token and the URL are never returned. */
  hasToken: boolean;
  lastCalledAt: string | null;
  lastError: string | null;
  lastStatus: number | null;
  provider: string;
}

export interface FlagGuardrail {
  comparisons: GuardrailComparison[];
  error: string | null;
  flag: string;
  monitor: Detector;
  rateName: string;
  rollback: GuardrailRollback | null;
}

export function flagGuardrailsOptions(
  organizationSlug: string,
  flag: string | undefined
) {
  return apiOptions.as<FlagGuardrail[]>()(
    '/organizations/$organizationIdOrSlug/sessions-v2/flag-guardrails/',
    {
      path: {organizationIdOrSlug: organizationSlug},
      query: {flag, project: -1},
      staleTime: 60_000,
    }
  );
}

/**
 * The flag rollout guardrails of a flag, or of every flag when none is given (one
 * request for a page of flags). Empty, and no request, without sessions v2.
 */
export function useFlagGuardrails(flag?: string) {
  const organization = useOrganization();
  const enabled = organization.features.includes('sessions-v2');
  return useQuery({...flagGuardrailsOptions(organization.slug, flag), enabled});
}

/**
 * Whether a guardrail of the flag finds the flag-on sessions significantly worse
 * somewhere now: its worst comparison, else null.
 */
export function worstComparison(guardrails: FlagGuardrail[] | undefined) {
  let worst: GuardrailComparison | null = null;
  for (const guardrail of guardrails ?? []) {
    for (const comparison of guardrail.comparisons) {
      if (
        comparison.significant &&
        comparison.enoughSessions &&
        (worst === null || (comparison.zScore ?? 0) > (worst.zScore ?? 0))
      ) {
        worst = comparison;
      }
    }
  }
  return worst;
}

export function guardrailWhere(comparison: GuardrailComparison) {
  return comparison.cohort
    ? `${comparison.cohort[0]}=${comparison.cohort[1]}`
    : t('All sessions');
}

/**
 * Beside an event's flag: "Guardrail: +43.7 pts for browser.name=Firefox" when a
 * guardrail of the flag finds its flag-on sessions significantly worse now. That
 * is direct evidence, so it shows whether or not the flag changed in the issue's
 * window (what makes it Suspect).
 */
export function FlagGuardrailBadge({flag}: {flag: string}) {
  // Every flag's guardrails at once: one request for all the event's flags.
  const {data} = useFlagGuardrails();
  const worst = worstComparison(data?.filter(guardrail => guardrail.flag === flag));
  if (!worst) {
    return null;
  }
  return (
    <InfoText
      as="div"
      size="sm"
      wrap="nowrap"
      variant="danger"
      title={t(
        '%s of flag-on sessions against %s of flag-off ones in %s (z %s).',
        formatPercentage(worst.treatment.badShare, 1),
        formatPercentage(worst.control.badShare, 1),
        worst.release,
        worst.zScore?.toFixed(1) ?? '—'
      )}
    >
      {t(
        'Guardrail: +%s pts for %s',
        (worst.excess * 100).toFixed(1),
        guardrailWhere(worst)
      )}
    </InfoText>
  );
}
