import {useQuery} from '@tanstack/react-query';

import {Select} from '@sentry/scraps/select';

import {t} from 'sentry/locale';
import type {Detector} from 'sentry/types/workflowEngine/detectors';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useProjects} from 'sentry/utils/useProjects';
import {detectorListApiOptions} from 'sentry/views/detectors/hooks';

interface TriggerMonitorsProps {
  monitorIds: string[];
  /**
   * Called with the selected monitors and the projects they are in
   */
  onChange: (monitorIds: string[], projectIds: string[]) => void;
  disabled?: boolean;
}

/**
 * Picks the monitors whose issues start a triggered automation. A project's issue
 * stream monitor sees every issue in the project.
 */
export function TriggerMonitors({monitorIds, onChange, disabled}: TriggerMonitorsProps) {
  const organization = useOrganization();
  const {projects} = useProjects();
  const {data: monitors = [], isPending} = useQuery({
    ...detectorListApiOptions(organization, {
      includeIssueStreamDetectors: true,
      limit: 100,
    }),
    select: data => data.json,
  });

  const getLabel = (monitor: Detector) => {
    const slug =
      projects.find(project => project.id === monitor.projectId)?.slug ??
      monitor.projectId;
    return monitor.type === 'issue_stream'
      ? t('All issues in %s', slug)
      : `${monitor.name} (${slug})`;
  };

  return (
    <Select
      multiple
      aria-label={t('Monitors')}
      loading={isPending}
      disabled={disabled}
      value={monitorIds}
      options={monitors.map(monitor => ({value: monitor.id, label: getLabel(monitor)}))}
      onChange={(selected: Array<{value: string}>) => {
        const next = selected.map(option => option.value);
        onChange(next, [
          ...new Set(
            monitors
              .filter(monitor => next.includes(monitor.id))
              .flatMap(monitor => monitor.projectId ?? [])
          ),
        ]);
      }}
    />
  );
}
