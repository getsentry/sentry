import {LinkButton} from '@sentry/scraps/button';
import {Container, Flex} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {Text} from '@sentry/scraps/text';

import type {AnnotationItem} from 'sentry/components/charts/annotations/types';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {t, tn} from 'sentry/locale';
import {MutableSearch} from 'sentry/utils/tokenizeSearch';
import {useOrganization} from 'sentry/utils/useOrganization';

import {useSessionRegressions} from './api';
import type {SessionRegression} from './types';
import {getIssuePathname, getSessionRegressionsIssuesTarget} from './urls';

/**
 * The page's query narrowed to a regression's cohort and release, so the chart
 * and the table show the sessions it is about.
 */
export function regressionQuery(query: string, regression: SessionRegression) {
  const search = new MutableSearch(query);
  for (const {key, value} of regression.split) {
    search.setFilterValues(key, [value]);
  }
  if (regression.release) {
    search.setFilterValues('release', [regression.release]);
  }
  return search.formatString();
}

/**
 * Each regression as a pinned annotation on the sessions chart: a marker where
 * it opened, with a line along the top while it is open. Its tooltip is
 * headed by the regression itself, not an annotation category.
 */
export function regressionAnnotations(
  regressions: readonly SessionRegression[]
): AnnotationItem[] {
  return regressions.flatMap(regression =>
    regression.openPeriods.map((period, index) => ({
      id: `session-regression-${regression.id}-${index}`,
      // `flag` annotations are headed by their title alone.
      kind: 'flag' as const,
      category: 'custom' as const,
      start: new Date(period.start).getTime(),
      end: period.end === null ? ('ongoing' as const) : new Date(period.end).getTime(),
      title: t(
        'Session regression: %s (%s%s)',
        regression.title,
        regression.shortId,
        regression.status === 'resolved' ? t(', resolved') : ''
      ),
      pinned: true,
    }))
  );
}

/**
 * The regression a click on the chart's annotations is about: the newest one
 * that opened in the clicked bucket, or else the newest open during it (a
 * marker for a regression that opened before the range).
 */
export function regressionAt(
  regressions: readonly SessionRegression[],
  start: number,
  end: number
) {
  const opened = (period: SessionRegression['openPeriods'][number]) =>
    new Date(period.start).getTime();
  const closed = (period: SessionRegression['openPeriods'][number]) =>
    period.end === null ? Infinity : new Date(period.end).getTime();
  return (
    regressions.find(regression =>
      regression.openPeriods.some(
        period => opened(period) >= start && opened(period) < end
      )
    ) ??
    regressions.find(regression =>
      regression.openPeriods.some(
        period => opened(period) < end && closed(period) >= start
      )
    )
  );
}

interface SessionRegressionsSummaryProps {
  /**
   * Refetch while the page is live, so a regression opened tonight shows up.
   */
  refetchInterval?: number | false;
}

/**
 * The session regression detector's open issues as one row in the main column:
 * how many, the newest, and a link to all of them in Issues. Regressions are
 * issues, so they are listed in the issue stream, not on this page. Nothing
 * shows while none is open.
 */
export function SessionRegressionsSummary({
  refetchInterval,
}: SessionRegressionsSummaryProps) {
  const organization = useOrganization();
  const {selection} = usePageFilters();
  const {data} = useSessionRegressions({refetchInterval});
  const regressions = data ?? [];
  const [newest] = regressions;
  if (!newest) {
    return null;
  }

  return (
    <Container
      padding="sm lg"
      radius="md"
      borderColor="primary"
      background="primary"
      data-test-id="session-regressions"
    >
      <Flex gap="md" align="center" wrap="wrap">
        <Text bold>
          {tn('%s regression open', '%s regressions open', regressions.length)}
        </Text>
        <Flex gap="sm" align="baseline" flex={1} minWidth="0">
          <Text variant="muted" size="sm">
            {t('Newest:')}
          </Text>
          <Link
            to={getIssuePathname(organization.slug, Number(newest.id))}
            aria-label={t('%s: %s', newest.shortId, newest.title)}
          >
            <Text size="sm" ellipsis>
              {newest.title}
            </Text>
          </Link>
          <Text variant="muted" size="xs" monospace>
            {newest.shortId}
          </Text>
          {newest.release && (
            <Text variant="muted" size="sm" ellipsis>
              {t('in %s', newest.release)}
            </Text>
          )}
        </Flex>
        <LinkButton
          size="xs"
          to={getSessionRegressionsIssuesTarget(organization.slug, selection)}
        >
          {t('View in Issues')}
        </LinkButton>
      </Flex>
    </Container>
  );
}
