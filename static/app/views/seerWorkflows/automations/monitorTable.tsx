import {Fragment, useState} from 'react';
import styled from '@emotion/styled';
import {IconChevron} from '@sentry/icons/chevron';
import {IconFire} from '@sentry/icons/fire';
import {useQuery} from '@tanstack/react-query';

import {Tag} from '@sentry/scraps/badge';
import {Button} from '@sentry/scraps/button';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {Table, type SortDirection, type TableColumnConfig} from '@sentry/scraps/table';
import {Text} from '@sentry/scraps/text';
import {Tooltip} from '@sentry/scraps/tooltip';

import {Hovercard} from 'sentry/components/hovercard';
import ProjectBadge from 'sentry/components/idBadge/projectBadge';
import {Placeholder} from 'sentry/components/placeholder';
import {TimeSince} from 'sentry/components/timeSince';
import {ActionMetadata} from 'sentry/components/workflowEngine/ui/actionMetadata';
import {t, tn} from 'sentry/locale';
import {GroupStatus} from 'sentry/types/group';
import type {Automation} from 'sentry/types/workflowEngine/automations';
import type {MetricDetector} from 'sentry/types/workflowEngine/detectors';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useProjects} from 'sentry/utils/useProjects';
import {automationsApiOptions} from 'sentry/views/automations/hooks';
import {MetricDetectorDetailsDetect} from 'sentry/views/detectors/components/details/metric/detect';
import {DetectorLink} from 'sentry/views/detectors/components/detectorLink';
import {AUTO_REFRESH_INTERVAL} from 'sentry/views/seerWorkflows/utils';

import {AlertTargetTag, type AlertTarget} from './alertTargetTag';

const MAX_VISIBLE_TARGETS = 2;

const COLUMNS: TableColumnConfig[] = [
  {key: 'name', width: 'minmax(0, 1fr)'},
  {key: 'last-breach', visible: {sm: true}, width: '130px'},
  {key: 'notifies', visible: {md: true}, width: 'minmax(0, 220px)'},
  {key: 'action', width: 'auto'},
];

function useMonitorAlertTargets(monitorIds: string[]) {
  const organization = useOrganization();

  return useQuery({
    ...automationsApiOptions(organization, {detector: monitorIds.toSorted(), limit: 100}),
    enabled: monitorIds.length > 0,
    select: ({json}) => getAlertTargetsByMonitor(json),
    refetchInterval: AUTO_REFRESH_INTERVAL,
  });
}

function getAlertTargetsByMonitor(alerts: Automation[]) {
  const targetsByMonitor = new Map<string, AlertTarget[]>();
  for (const alert of alerts) {
    if (!alert.enabled) {
      continue;
    }
    const targets = alert.actionFilters.flatMap(filter =>
      (filter.actions ?? []).flatMap(action => {
        const metadata = ActionMetadata[action.type];
        // Actions without metadata, like Seer's own, don't notify anyone
        return metadata
          ? {type: action.type, label: action.config.targetDisplay ?? metadata.name}
          : [];
      })
    );
    for (const monitorId of alert.detectorIds) {
      const known = targetsByMonitor.get(monitorId) ?? [];
      for (const target of targets) {
        if (!known.some(k => k.type === target.type && k.label === target.label)) {
          known.push(target);
        }
      }
      targetsByMonitor.set(monitorId, known);
    }
  }
  return targetsByMonitor;
}

function AlertTargets({
  targets,
  isPending,
  isError,
}: {
  isError: boolean;
  isPending: boolean;
  targets: AlertTarget[] | undefined;
}) {
  if (isPending) {
    return <Placeholder height="20px" width="120px" />;
  }
  if (isError) {
    return (
      <Text size="sm" variant="muted">
        {t('Unavailable')}
      </Text>
    );
  }
  if (!targets?.length) {
    return (
      <Text size="sm" variant="muted">
        {t('No alerts')}
      </Text>
    );
  }
  const hidden = targets.slice(MAX_VISIBLE_TARGETS);
  return (
    <Flex gap="xs" wrap="wrap" minWidth={0}>
      {targets.slice(0, MAX_VISIBLE_TARGETS).map(target => (
        <AlertTargetTag key={`${target.type}:${target.label}`} target={target} />
      ))}
      {hidden.length > 0 && (
        <Tooltip title={hidden.map(target => target.label).join(', ')} skipWrapper>
          <Tag variant="muted">{`+${hidden.length}`}</Tag>
        </Tooltip>
      )}
    </Flex>
  );
}

function LastBreach({monitor}: {monitor: MetricDetector}) {
  const organization = useOrganization();
  const group = monitor.latestGroup;

  if (!group) {
    return (
      <Text size="sm" variant="muted">
        {t('No breaches')}
      </Text>
    );
  }

  return (
    <Stack gap="xs" align="start">
      {group.status === GroupStatus.UNRESOLVED && (
        <Tag variant="danger" icon={<IconFire />}>
          {t('Breached')}
        </Tag>
      )}
      <Link to={`/organizations/${organization.slug}/issues/${group.id}/`}>
        <Text size="sm" variant="muted">
          <TimeSince date={group.lastSeen} unitStyle="short" />
        </Text>
      </Link>
    </Stack>
  );
}

type Props = {
  monitors: MetricDetector[];
  renderAction: (monitor: MetricDetector) => React.ReactNode;
  emptyMessage?: string;
  groupByProject?: boolean;
  isError?: boolean;
  /**
   * Makes the Last breach header sortable
   */
  lastBreachSort?: {direction: SortDirection; onSort: () => void};
  pendingRows?: number;
};

export function MonitorTable({
  monitors,
  renderAction,
  emptyMessage,
  groupByProject,
  isError,
  lastBreachSort,
  pendingRows = 0,
}: Props) {
  const alertTargets = useMonitorAlertTargets(monitors.map(monitor => monitor.id));
  const {projects} = useProjects();
  const [collapsed, setCollapsed] = useState<Set<string>>(() => new Set());
  const projectGroups = groupByProject
    ? Array.from(
        Map.groupBy(monitors, monitor => monitor.projectId),
        ([id, group]) => ({
          id,
          project: projects.find(project => project.id === id),
          monitors: group,
        })
      ).sort((a, b) => (a.project?.slug ?? a.id).localeCompare(b.project?.slug ?? b.id))
    : [];

  const toggleProject = (projectId: string) =>
    setCollapsed(previous => {
      const next = new Set(previous);
      if (!next.delete(projectId)) {
        next.add(projectId);
      }
      return next;
    });

  const renderRow = (monitor: MetricDetector) => (
    <Table.Row key={monitor.id}>
      <Table.RowCell>
        <Hovercard
          header={monitor.name}
          body={<MetricDetectorDetailsDetect detector={monitor} />}
          position="right-start"
          containerDisplayMode="block"
          style={{minWidth: 0}}
        >
          <DetectorLink detector={monitor} openInNewTab />
        </Hovercard>
      </Table.RowCell>
      <Table.RowCell>
        <LastBreach monitor={monitor} />
      </Table.RowCell>
      <Table.RowCell>
        <AlertTargets
          targets={alertTargets.data?.get(monitor.id)}
          isPending={alertTargets.isPending}
          isError={alertTargets.isError}
        />
      </Table.RowCell>
      <Table.RowCell justify="end">{renderAction(monitor)}</Table.RowCell>
    </Table.Row>
  );

  return (
    <Table
      columns={COLUMNS}
      header={
        <Table.HeaderRow>
          <Table.HeaderCell>{t('Monitor')}</Table.HeaderCell>
          <Table.HeaderCell
            sort={lastBreachSort?.direction}
            handleSortClick={lastBreachSort?.onSort}
          >
            {t('Last breach')}
          </Table.HeaderCell>
          <Table.HeaderCell>{t('Notifies')}</Table.HeaderCell>
          <Table.HeaderCell />
        </Table.HeaderRow>
      }
    >
      {isError && <Table.Error />}
      {!isError &&
        pendingRows > 0 &&
        Array.from({length: pendingRows}, (_, index) => (
          <Table.Row key={index}>
            <Table.RowCell>
              <Stack gap="xs" width="100%">
                <Placeholder height="20px" width="50%" />
                <Placeholder height="16px" width="70%" />
              </Stack>
            </Table.RowCell>
            <Table.RowCell>
              <Placeholder height="20px" />
            </Table.RowCell>
            <Table.RowCell>
              <Placeholder height="20px" />
            </Table.RowCell>
            <Table.RowCell />
          </Table.Row>
        ))}
      {!isError && pendingRows === 0 && monitors.length === 0 && (
        <Table.Empty>{emptyMessage ?? t('No monitors found')}</Table.Empty>
      )}
      {!isError &&
        pendingRows === 0 &&
        (projectGroups.length > 1
          ? projectGroups.map(group => {
              const isCollapsed = collapsed.has(group.id);
              return (
                <Fragment key={group.id}>
                  <GroupHeaderRow onClick={() => toggleProject(group.id)}>
                    <Table.RowCell column="1 / -2" gap="sm" padding="sm xl">
                      {group.project ? (
                        <ProjectBadge
                          project={group.project}
                          avatarSize={16}
                          disableLink
                        />
                      ) : (
                        <Text>{t('Project %s', group.id)}</Text>
                      )}
                      <Text size="sm" variant="muted">
                        {tn('%s monitor', '%s monitors', group.monitors.length)}
                      </Text>
                    </Table.RowCell>
                    {/* Same size as the row actions, so this column keeps its width with every group collapsed */}
                    <Table.RowCell justify="end" padding="sm xl">
                      <Button
                        size="xs"
                        variant="transparent"
                        aria-label={group.project?.slug ?? t('Project %s', group.id)}
                        aria-expanded={!isCollapsed}
                        icon={<IconChevron direction={isCollapsed ? 'down' : 'up'} />}
                        onClick={event => {
                          event.stopPropagation();
                          toggleProject(group.id);
                        }}
                      />
                    </Table.RowCell>
                  </GroupHeaderRow>
                  {!isCollapsed && group.monitors.map(renderRow)}
                </Fragment>
              );
            })
          : monitors.map(renderRow))}
    </Table>
  );
}

// The whole row toggles its group; the button keeps it reachable by keyboard
const GroupHeaderRow = styled(Table.Row)`
  cursor: pointer;
  background: ${p => p.theme.tokens.background.secondary};

  &:hover {
    background-image: linear-gradient(
      ${p => p.theme.tokens.interactive.transparent.neutral.background.hover},
      ${p => p.theme.tokens.interactive.transparent.neutral.background.hover}
    );
  }

  &:active {
    background-image: linear-gradient(
      ${p => p.theme.tokens.interactive.transparent.neutral.background.active},
      ${p => p.theme.tokens.interactive.transparent.neutral.background.active}
    );
  }
`;
