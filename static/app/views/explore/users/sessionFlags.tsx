import type {TagVariant} from '@sentry/scraps/theme';

import {t, tn} from 'sentry/locale';
import {
  getMatchedClassifiers,
  type ConversationClassifier,
} from 'sentry/views/explore/conversations/hooks/useConversations';
import {
  getMatchedVerdicts,
  isFlaggingVerdict,
} from 'sentry/views/explore/sessions/classifierVerdicts';
import type {HealthMarker, SessionRow} from 'sentry/views/explore/sessions/types';

export type SessionFlagKind =
  | 'crashed'
  | 'abnormal'
  | 'unhandled'
  | 'errored'
  | 'rage-clicks'
  | 'marker'
  | 'classifier';

export interface SessionFlag {
  key: string;
  kind: SessionFlagKind;
  label: string;
  variant: TagVariant;
}

/**
 * Markers that only restate the session's status, which the status flag
 * already shows.
 */
const STATUS_MARKER_QUERIES = new Set([
  'session.status:crashed',
  'session.status:abnormal',
  'session.status:errored',
  'session.status:unhandled',
  'session.errors:>0',
]);

/**
 * What stands out about a session, worst first: its status, rage clicks in its
 * replay, the health markers it matches and the classifiers that matched its
 * conversations. A healthy session with none of those has no flags.
 */
export function getSessionFlags({
  session,
  markers = [],
  rageClicks = 0,
  classifiers = [],
}: {
  session: SessionRow;
  classifiers?: ConversationClassifier[];
  markers?: HealthMarker[];
  rageClicks?: number;
}): SessionFlag[] {
  const flags: SessionFlag[] = [];

  switch (session.status) {
    case 'crashed':
      flags.push({
        key: 'crashed',
        kind: 'crashed',
        label: t('Crashed'),
        variant: 'danger',
      });
      break;
    case 'abnormal':
      flags.push({
        key: 'abnormal',
        kind: 'abnormal',
        label: t('Abnormal'),
        variant: 'danger',
      });
      break;
    case 'unhandled':
      flags.push({
        key: 'unhandled',
        kind: 'unhandled',
        label: t('Unhandled'),
        variant: 'warning',
      });
      break;
    default:
      if (session.status === 'errored' || session.errors > 0) {
        flags.push({
          key: 'errored',
          kind: 'errored',
          label: tn('%s error', '%s errors', Math.max(session.errors, 1)),
          variant: 'warning',
        });
      }
  }

  if (rageClicks > 0) {
    flags.push({
      key: 'rage-clicks',
      kind: 'rage-clicks',
      label: tn('%s rage click', '%s rage clicks', rageClicks),
      variant: 'warning',
    });
  }

  for (const marker of markers) {
    // Classifier markers are the session's verdicts, flagged below.
    if (
      STATUS_MARKER_QUERIES.has(marker.query.trim()) ||
      marker.source === 'classifier'
    ) {
      continue;
    }
    flags.push({
      key: `marker-${marker.id}`,
      kind: 'marker',
      label: marker.name,
      variant: 'promotion',
    });
  }

  const seen = new Set<string>();
  // The session's own verdicts (rows of the session) say whether a match is bad
  // news; praise isn't a flag.
  for (const verdict of getMatchedVerdicts(session.classifiers)) {
    seen.add(verdict.attribute);
    if (!isFlaggingVerdict(verdict)) {
      continue;
    }
    flags.push({
      key: `classifier-${verdict.attribute}`,
      kind: 'classifier',
      label: verdict.label,
      variant: 'info',
    });
  }
  for (const classifier of getMatchedClassifiers(classifiers)) {
    if (seen.has(classifier.resultAttribute.replace(/^sentry\.enrichment\./, ''))) {
      continue;
    }
    if (seen.has(classifier.classifierId)) {
      continue;
    }
    seen.add(classifier.classifierId);
    flags.push({
      key: `classifier-${classifier.classifierId}`,
      kind: 'classifier',
      label: classifier.name,
      variant: 'info',
    });
  }

  return flags;
}

export function isFlagged(flags: SessionFlag[]) {
  return flags.length > 0;
}
