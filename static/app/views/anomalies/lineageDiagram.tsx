import {Fragment} from 'react';

import {Flex, Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';

import type {CurrentAnomaly} from './types';
import {getAnomalyPath} from './utils';

interface LineageDiagramProps {
  anomaly: CurrentAnomaly;
  organizationSlug: string;
  projectName: (projectId: string) => string;
  /** Other open anomalies, shown when they share the project. */
  related: CurrentAnomaly[];
}

function Node({
  label,
  detail,
  active,
}: {
  label: string;
  active?: boolean;
  detail?: string;
}) {
  return (
    <Stack
      gap="2xs"
      padding="md lg"
      radius="md"
      borderColor={active ? 'accent.vibrant' : 'primary'}
      background={active ? 'secondary' : 'primary'}
      minWidth="160px"
    >
      <Text bold ellipsis>
        {label}
      </Text>
      {detail ? (
        <Text size="sm" variant="muted" ellipsis>
          {detail}
        </Text>
      ) : null}
    </Stack>
  );
}

function Edge() {
  return (
    <Text variant="muted" aria-hidden>
      →
    </Text>
  );
}

function seriesLabel(anomaly: CurrentAnomaly) {
  return `${anomaly.evidence.signal} · ${anomaly.evidence.metric}`;
}

/**
 * The anomaly API identifies where an anomaly is: project, environment, signal,
 * metric and dimension. It doesn't return service dependencies, so the lineage
 * is built from those fields and from other open anomalies in the same project.
 */
export function LineageDiagram({
  anomaly,
  related,
  projectName,
  organizationSlug,
}: LineageDiagramProps) {
  const siblings = related.filter(
    other => other.groupKey !== anomaly.groupKey && other.projectId === anomaly.projectId
  );

  return (
    <Flex align="center" gap="lg" wrap="wrap">
      <Node
        label={projectName(anomaly.projectId)}
        detail={anomaly.environment || t('all environments')}
      />
      <Edge />
      <Stack gap="md">
        <Flex align="center" gap="lg">
          <Node
            active
            label={seriesLabel(anomaly)}
            detail={anomaly.evidence.dimensionValue ?? t('whole project')}
          />
        </Flex>
        {siblings.map(sibling => (
          <Fragment key={sibling.groupKey}>
            <Link to={getAnomalyPath(organizationSlug, sibling.groupKey)}>
              <Node
                label={seriesLabel(sibling)}
                detail={sibling.evidence.dimensionValue ?? t('whole project')}
              />
            </Link>
          </Fragment>
        ))}
      </Stack>
    </Flex>
  );
}
