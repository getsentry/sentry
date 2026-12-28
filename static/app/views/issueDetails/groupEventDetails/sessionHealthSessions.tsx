import {Fragment} from 'react';
import moment from 'moment-timezone';

import {LinkButton} from '@sentry/scraps/button';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';
import type {Event} from 'sentry/types/event';
import type {Group} from 'sentry/types/group';
import {IssueType} from 'sentry/types/group';
import type {Project} from 'sentry/types/project';
import {getUtcDateString} from 'sentry/utils/dates';
import {MutableSearch} from 'sentry/utils/tokenizeSearch';
import {useOrganization} from 'sentry/utils/useOrganization';
import {getSessionsPathname} from 'sentry/views/explore/sessions/urls';
import {getUsersPathname} from 'sentry/views/explore/users/common';
import {SectionKey} from 'sentry/views/issueDetails/context';
import {FoldSection} from 'sentry/views/issueDetails/foldSection';

/**
 * What the detectors put in a session health occurrence's evidence data, as far
 * as it says which sessions the issue is about. The API camel-cases its keys.
 */
interface SessionHealthEvidence {
  /**
   * Monitors: the cohort's value (`Safari`); guardrails: `[attribute, value]`.
   */
  cohort?: string | [string, string] | null;
  config?: {
    classifier?: string;
    flag?: string;
    groupBy?: string | null;
    markerId?: string;
    query?: string;
    timeWindow?: number;
    treatment?: string;
  };
  flag?: string;
  /**
   * The regression detector's kind: `marker`, `classifier` or `volume`.
   */
  kind?: string;
  markerId?: string | null;
  metric?: string;
  release?: string | null;
  /**
   * The regression detector's cohort.
   */
  split?: Array<{key: string; value: string}>;
  treatment?: {value?: string};
  windowEnd?: string;
}

/**
 * The regression detector compares the last 24 hours against the week before.
 */
const REGRESSION_WINDOW_SECONDS = 24 * 60 * 60;

export interface SessionHealthTarget {
  /**
   * The same narrowing, for the arm that is not the issue's: a guardrail's flag-off
   * sessions. Null when there is no comparison arm.
   */
  controlQuery: string | null;
  /**
   * The Sessions page's health marker to select, when the issue is about one.
   */
  marker: string | null;
  /**
   * The sessions the issue is about, in the sessions search grammar.
   */
  query: string;
  /**
   * The window the detector read, ending when the issue last fired.
   */
  range: {end: string; start: string};
}

/**
 * Which sessions a session health issue is about, from its occurrence's evidence:
 * its cohort, release and flag, and the window the detector read.
 */
export function sessionHealthTarget(event: Event): SessionHealthTarget | null {
  const evidence = event.occurrence?.evidenceData as SessionHealthEvidence | undefined;
  if (!evidence) {
    return null;
  }
  const config = evidence.config ?? {};
  const search = new MutableSearch(config.query ?? '');
  let marker: string | null = null;
  let controlQuery: string | null = null;

  if (evidence.kind === 'flag_guardrail') {
    const flag = evidence.flag ?? config.flag;
    if (Array.isArray(evidence.cohort)) {
      search.setFilterValues(evidence.cohort[0], [evidence.cohort[1]]);
    }
    if (evidence.release) {
      search.setFilterValues('release', [evidence.release]);
    }
    if (flag) {
      const control = new MutableSearch(search.formatString());
      search.setFilterValues(`flags.${flag}`, [
        evidence.treatment?.value ?? config.treatment ?? 'true',
      ]);
      control.setFilterValues(`flags.${flag}`, ['false']);
      controlQuery = control.formatString();
    }
    marker = config.markerId ?? null;
  } else if (evidence.split) {
    // The nightly regression detector.
    for (const {key, value} of evidence.split) {
      search.setFilterValues(key, [value]);
    }
    if (evidence.release) {
      search.setFilterValues('release', [evidence.release]);
    }
    if (evidence.kind === 'marker') {
      marker = evidence.markerId ?? null;
    } else if (evidence.kind === 'classifier' && evidence.markerId) {
      marker = evidence.markerId;
    }
  } else {
    // A session health monitor or SLO.
    if (config.groupBy && typeof evidence.cohort === 'string') {
      search.setFilterValues(config.groupBy, [evidence.cohort]);
    }
    marker =
      config.markerId ?? (config.classifier ? `classifier:${config.classifier}` : null);
  }

  const seconds =
    evidence.kind === 'flag_guardrail' || !evidence.split
      ? (config.timeWindow ?? REGRESSION_WINDOW_SECONDS)
      : REGRESSION_WINDOW_SECONDS;
  const end = moment.utc(evidence.windowEnd ?? event.dateCreated ?? undefined);
  const start = end.clone().subtract(seconds, 'seconds');
  return {
    query: search.formatString(),
    controlQuery,
    marker,
    range: {start: getUtcDateString(start), end: getUtcDateString(end)},
  };
}

/**
 * The query string the Sessions and Users pages are opened with from an issue:
 * its sessions, the window it read, and the issue to come back to.
 */
function pageQuery(
  target: SessionHealthTarget,
  group: Group,
  project: Project,
  query: string
) {
  return {
    project: project.id,
    query,
    start: target.range.start,
    end: target.range.end,
    issue: group.id,
  };
}

/**
 * The sessions and users behind a session health issue: links that open the
 * Sessions and Users pages on its cohort, release and window, with a way back.
 */
export function SessionHealthSessions({
  event,
  group,
  project,
}: {
  event: Event;
  group: Group;
  project: Project;
}) {
  const organization = useOrganization();
  if (
    group.issueType !== IssueType.SESSION_HEALTH &&
    group.issueType !== IssueType.SESSION_HEALTH_REGRESSION
  ) {
    return null;
  }
  const target = sessionHealthTarget(event);
  if (!target) {
    return null;
  }
  const sessionsQuery = pageQuery(target, group, project, target.query);
  return (
    <FoldSection sectionKey={SectionKey.SESSION_HEALTH_SESSIONS} title={t('Sessions')}>
      <Stack gap="md">
        <Text variant="muted" size="sm">
          {target.query
            ? t(
                'The sessions this issue is about (%s), in the window the detector read.',
                target.query
              )
            : t("The project's sessions, in the window the detector read.")}
        </Text>
        <Flex gap="sm" wrap="wrap">
          <LinkButton
            size="sm"
            to={{
              pathname: getSessionsPathname(organization.slug),
              query: {
                ...sessionsQuery,
                ...(target.marker ? {marker: target.marker} : {}),
                live: 'false',
              },
            }}
          >
            {t('Open in Sessions')}
          </LinkButton>
          <LinkButton
            size="sm"
            to={{pathname: getUsersPathname(organization.slug), query: sessionsQuery}}
          >
            {t('Affected users')}
          </LinkButton>
          {target.controlQuery !== null && (
            <Fragment>
              <LinkButton
                size="sm"
                to={{
                  pathname: getSessionsPathname(organization.slug),
                  query: {
                    ...pageQuery(target, group, project, target.controlQuery),
                    ...(target.marker ? {marker: target.marker} : {}),
                    live: 'false',
                  },
                }}
              >
                {t('Compare with flag off')}
              </LinkButton>
            </Fragment>
          )}
        </Flex>
      </Stack>
    </FoldSection>
  );
}
