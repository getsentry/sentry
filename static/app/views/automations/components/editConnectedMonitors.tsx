import {Fragment, useCallback, useContext, useEffect, useRef, useState} from 'react';
import styled from '@emotion/styled';
import {IconAdd} from '@sentry/icons/add';
import {IconEdit} from '@sentry/icons/edit';
import {useQueryClient} from '@tanstack/react-query';
import {parseAsInteger, parseAsNativeArrayOf, useQueryState} from 'nuqs';

import {Alert} from '@sentry/scraps/alert';
import {Button, LinkButton} from '@sentry/scraps/button';
import {useDrawer, DrawerHeader} from '@sentry/scraps/drawer';
import {DisabledTip} from '@sentry/scraps/info';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {Radio} from '@sentry/scraps/radio';
import {Select, type SelectValue} from '@sentry/scraps/select';
import {Text} from '@sentry/scraps/text';

import {IdBadge} from 'sentry/components/idBadge';
import {LoadingError} from 'sentry/components/loadingError';
import {PageFiltersContainer} from 'sentry/components/pageFilters/container';
import {ProjectPageFilter} from 'sentry/components/pageFilters/project/projectPageFilter';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {Placeholder} from 'sentry/components/placeholder';
import {Container as WorkflowEngineContainer} from 'sentry/components/workflowEngine/ui/container';
import {FormSection} from 'sentry/components/workflowEngine/ui/formSection';
import {t} from 'sentry/locale';
import type {Automation} from 'sentry/types/workflowEngine/automations';
import type {Detector} from 'sentry/types/workflowEngine/detectors';
import {defined} from 'sentry/utils/defined';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useProjects} from 'sentry/utils/useProjects';
import {getNoAllProjectsWritePermissionTooltip} from 'sentry/views/automations/hooks/useCanEditAutomation';
import {useConnectedDetectors} from 'sentry/views/automations/hooks/useConnectedDetectors';
import {
  canConnectAutomationToDetector,
  hasAutomationWriteAccess,
  hasOrganizationAutomationWriteAccess,
} from 'sentry/views/automations/utils/permissions';
import {DetectorSearch} from 'sentry/views/detectors/components/detectorSearch';
import {detectorListApiOptions} from 'sentry/views/detectors/hooks';
import {makeMonitorCreatePathname} from 'sentry/views/detectors/pathnames';
import {useCanEditDetectorWorkflowConnections} from 'sentry/views/detectors/utils/useCanEditDetector';

import {useAutomationFormContext, useAutomationFormValue} from './forms/context';
import {AutomationBuilderErrorContext} from './automationBuilderErrorContext';
import {ConnectedMonitorsList} from './connectedMonitorsList';

type MonitorMode = 'allProjects' | 'project' | 'specific';

function getInitialMonitorMode(
  connectedDetectors: Detector[],
  allProjects: boolean | undefined
): MonitorMode {
  if (
    allProjects ||
    connectedDetectors.some(d => d.type === 'issue_stream' && d.projectId === null)
  ) {
    return 'allProjects';
  }

  if (
    !connectedDetectors.length ||
    connectedDetectors.every(d => d.type === 'issue_stream')
  ) {
    return 'project';
  }

  return 'specific';
}

function ConnectedMonitors({
  connectedIds,
  toggleConnected,
}: {
  connectedIds: Automation['detectorIds'];
  toggleConnected?: (params: {detector: Detector}) => void;
}) {
  const [cursor, setCursor] = useState<string | undefined>(undefined);

  return (
    <StyledSection title={t('Connected Monitors')}>
      <ConnectedMonitorsList
        data-test-id="drawer-connected-monitors-list"
        detectorIds={connectedIds}
        connectedDetectorIds={new Set(connectedIds)}
        toggleConnected={toggleConnected}
        cursor={cursor}
        onCursor={setCursor}
        limit={null}
        openInNewTab
      />
    </StyledSection>
  );
}

function AllMonitors({
  connectedIds,
  toggleConnected,
}: {
  connectedIds: Automation['detectorIds'];
  toggleConnected: (params: {detector: Detector}) => void;
}) {
  const [searchQuery, setSearchQuery] = useState('');
  const [cursor, setCursor] = useState<string | undefined>(undefined);
  const onSearch = useCallback((query: string) => {
    setSearchQuery(query);
    setCursor(undefined);
  }, []);
  const {selection} = usePageFilters();

  return (
    <PageFiltersContainer>
      <FormSection title={t('All Monitors')}>
        <Flex gap="xl">
          <ProjectPageFilter storageNamespace="automationDrawer" />
          <div style={{flexGrow: 1}}>
            <DetectorSearch initialQuery={searchQuery} onSearch={onSearch} />
          </div>
        </Flex>
        <ConnectedMonitorsList
          data-test-id="drawer-all-monitors-list"
          connectedDetectorIds={new Set(connectedIds)}
          toggleConnected={toggleConnected}
          emptyMessage={t('No monitors found')}
          cursor={cursor}
          onCursor={setCursor}
          query={searchQuery}
          projectIds={selection.projects}
          openInNewTab
        />
      </FormSection>
    </PageFiltersContainer>
  );
}

function ConnectMonitorsDrawer({
  initialIds,
  setDetectorIds,
}: {
  initialIds: string[];
  setDetectorIds: (ids: Automation['detectorIds']) => void;
}) {
  const organization = useOrganization();
  const queryClient = useQueryClient();
  const {projects} = useProjects();

  // Because GlobalDrawer is rendered outside of our form context, we need to duplicate the state here
  const [localDetectorIds, setLocalDetectorIds] = useState(initialIds);

  const toggleConnected = ({detector}: {detector: Detector}) => {
    const project = projects.find(p => p.id === detector.projectId);
    if (!canConnectAutomationToDetector({organization, detector, project})) {
      return;
    }

    const oldDetectorsData =
      queryClient.getQueryData(
        detectorListApiOptions(organization, {
          ids: localDetectorIds,
          includeIssueStreamDetectors: true,
        }).queryKey
      )?.json ?? [];

    const newDetectors = (
      oldDetectorsData.some(d => d.id === detector.id)
        ? oldDetectorsData.filter(d => d.id !== detector.id)
        : [...oldDetectorsData, detector]
    ).sort((a, b) => a.id.localeCompare(b.id)); // API will return ID ascending, so this avoids re-ordering
    const newDetectorIds = newDetectors.map(d => d.id);

    // Update the query cache to prevent the list from being fetched anew
    queryClient.setQueryData(
      detectorListApiOptions(organization, {
        ids: newDetectorIds,
        includeIssueStreamDetectors: true,
      }).queryKey,
      old => ({headers: old?.headers ?? {}, json: newDetectors})
    );

    setLocalDetectorIds(newDetectorIds);
    setDetectorIds(newDetectorIds);
  };

  return (
    <Fragment>
      <DrawerHeader hideBar />
      <DrawerContent>
        <ConnectedMonitors
          connectedIds={localDetectorIds}
          toggleConnected={toggleConnected}
        />
        <AllMonitors connectedIds={localDetectorIds} toggleConnected={toggleConnected} />
      </DrawerContent>
    </Fragment>
  );
}

function AllProjectIssuesSection({
  onProjectChange,
}: {
  onProjectChange: (projectIds: string[]) => void;
}) {
  const organization = useOrganization();
  const {form} = useAutomationFormContext();
  const {projects} = useProjects();
  const memberProjects: Array<SelectValue<string>> = [];
  const otherProjects: Array<SelectValue<string>> = [];

  for (const project of projects) {
    if (!hasAutomationWriteAccess({organization, project})) {
      continue;
    }
    (project.isMember ? memberProjects : otherProjects).push({
      value: project.id,
      label: project.slug,
      leadingItems: (
        <IdBadge
          project={project}
          avatarSize={20}
          avatarProps={{consistentWidth: true}}
          disableLink
          hideName
        />
      ),
    });
  }

  return (
    <Container maxWidth="400px">
      <form.AppField name="projectIds">
        {field => (
          <field.Layout.Stack label={t('Projects')}>
            <field.Base<HTMLInputElement>>
              {({ref, ...fieldProps}, {indicator}) => (
                <Container flex={1} minWidth={0}>
                  <Select<string>
                    {...fieldProps}
                    multiple
                    inputRef={ref}
                    placeholder={t('Select projects')}
                    value={field.state.value}
                    options={[
                      {label: t('My Projects'), options: memberProjects},
                      {label: t('Other'), options: otherProjects},
                    ]}
                    trailingItems={indicator}
                    onChange={options => {
                      const projectIds = options.map(option => option.value);
                      field.handleChange(projectIds);
                      onProjectChange(projectIds);
                    }}
                  />
                </Container>
              )}
            </field.Base>
          </field.Layout.Stack>
        )}
      </form.AppField>
    </Container>
  );
}

function SpecificMonitorsSection({
  connectedIds,
  setConnectedIds,
}: {
  connectedIds: Automation['detectorIds'];
  setConnectedIds: (ids: Automation['detectorIds']) => void;
}) {
  const ref = useRef<HTMLButtonElement>(null);
  const {openDrawer, closeDrawer, isDrawerOpen} = useDrawer();
  const organization = useOrganization();
  const {projects} = useProjects();
  const [, setProjectIds] = useQueryState(
    'project',
    parseAsNativeArrayOf(parseAsInteger)
  );

  const toggleDrawer = async () => {
    if (isDrawerOpen) {
      closeDrawer();
      return;
    }

    // For users which only have access to writable projects, preset the project filter
    // to the correct project list.
    if (!hasOrganizationAutomationWriteAccess(organization)) {
      await setProjectIds(
        projects
          .filter(project => hasAutomationWriteAccess({organization, project}))
          .map(project => Number(project.id))
          .slice(0, 50) // Limit to the same number that the project selector field allows
      );
    }

    openDrawer(
      () => (
        <ConnectMonitorsDrawer
          initialIds={connectedIds}
          setDetectorIds={setConnectedIds}
        />
      ),
      {
        ariaLabel: t('Connect Monitors'),
        shouldCloseOnLocationChange: nextLocation =>
          nextLocation.pathname !== window.location.pathname,
        shouldCloseOnInteractOutside: el => {
          if (!ref.current) {
            return true;
          }
          return !ref.current.contains(el);
        },
      }
    );
  };

  if (connectedIds.length > 0) {
    return (
      <Stack gap="lg">
        <ConnectedMonitorsList
          detectorIds={connectedIds}
          cursor={undefined}
          onCursor={() => {}}
          limit={null}
          openInNewTab
        />
        <Flex gap="md">
          <Button ref={ref} size="sm" icon={<IconEdit />} onClick={toggleDrawer}>
            {t('Edit Monitors')}
          </Button>
          <LinkButton
            size="sm"
            icon={<IconAdd />}
            href={makeMonitorCreatePathname(organization.slug)}
            external
          >
            {t('Create New Monitor')}
          </LinkButton>
        </Flex>
      </Stack>
    );
  }

  return (
    <Button
      ref={ref}
      size="sm"
      style={{width: 'min-content'}}
      variant="primary"
      icon={<IconAdd />}
      onClick={toggleDrawer}
    >
      {t('Connect Monitors')}
    </Button>
  );
}

export const CONNECTED_MONITORS_ERROR_ID = 'connectedMonitors';

function EditConnectedMonitorsContent({initialMode}: {initialMode: MonitorMode}) {
  const [monitorMode, setMonitorMode] = useState<MonitorMode>(initialMode);
  const specificMonitorIds = useRef<Automation['detectorIds']>([]);
  const {form} = useAutomationFormContext();
  const connectedIds = useAutomationFormValue('detectorIds');
  const setConnectedIds = useCallback(
    (ids: Automation['detectorIds']) => form.setFieldValue('detectorIds', ids),
    [form]
  );
  const errorContext = useContext(AutomationBuilderErrorContext);

  const handleModeChange = (newMode: MonitorMode) => {
    // Keep the selection outside the form while another source mode is active.
    if (monitorMode === 'specific') {
      specificMonitorIds.current = connectedIds;
    }
    setMonitorMode(newMode);
    setConnectedIds(newMode === 'specific' ? specificMonitorIds.current : []);
    form.setFieldValue('projectIds', []);
    form.setFieldValue('allProjects', newMode === 'allProjects');
    form.setFieldValue('specificMonitors', newMode === 'specific');
    if (
      newMode === 'allProjects' ||
      (newMode === 'specific' && specificMonitorIds.current.length > 0)
    ) {
      errorContext?.removeError(CONNECTED_MONITORS_ERROR_ID);
    }
  };
  const handleProjectChange = useCallback(
    (projectIds: string[]) => {
      if (projectIds.length) {
        errorContext?.removeError(CONNECTED_MONITORS_ERROR_ID);
      } else {
        setConnectedIds([]);
      }
    },
    [setConnectedIds, errorContext]
  );

  const handleSetConnectedIds = useCallback(
    (ids: Automation['detectorIds']) => {
      setConnectedIds(ids);
      if (ids.length) {
        errorContext?.removeError(CONNECTED_MONITORS_ERROR_ID);
      }
    },
    [setConnectedIds, errorContext]
  );

  const canEditAllProjects = useCanEditDetectorWorkflowConnections({projectId: null});

  const monitorModeChoices: Array<{
    label: string;
    mode: MonitorMode;
    disabledReason?: string;
  }> = [
    {mode: 'project', label: t('Alert on all issues in selected projects')},
    {mode: 'specific', label: t('Alert on specific monitors')},
    {
      mode: 'allProjects',
      label: t('Alert on all issues in all projects'),
      disabledReason: canEditAllProjects
        ? undefined
        : getNoAllProjectsWritePermissionTooltip(),
    },
  ];

  return (
    <WorkflowEngineContainer>
      <FormSection
        title={t('Source')}
        description={t(
          'Get alerted when new issues are detected or an issue changes state.'
        )}
      >
        <Stack gap="lg">
          <Stack role="radiogroup" aria-label={t('Connected monitors mode')} gap="md">
            {monitorModeChoices.map(({mode, label, disabledReason}) => (
              <Flex key={mode} as="label" align="center" gap="sm" margin="0">
                <Radio
                  name="monitorMode"
                  aria-label={label}
                  checked={monitorMode === mode}
                  disabled={Boolean(disabledReason)}
                  onChange={() => handleModeChange(mode)}
                />
                <Text variant={disabledReason ? 'muted' : undefined}>{label}</Text>
                {disabledReason && <DisabledTip title={disabledReason} size="xs" />}
              </Flex>
            ))}
          </Stack>
          {monitorMode === 'project' ? (
            <AllProjectIssuesSection onProjectChange={handleProjectChange} />
          ) : monitorMode === 'specific' ? (
            <SpecificMonitorsSection
              connectedIds={connectedIds}
              setConnectedIds={handleSetConnectedIds}
            />
          ) : null}
          {errorContext?.errors[CONNECTED_MONITORS_ERROR_ID] && (
            <Alert variant="danger">
              {errorContext.errors[CONNECTED_MONITORS_ERROR_ID]}
            </Alert>
          )}
        </Stack>
      </FormSection>
    </WorkflowEngineContainer>
  );
}

export function EditConnectedMonitors() {
  const {form} = useAutomationFormContext();
  const connectedIds = useAutomationFormValue('detectorIds');
  const [firstLoad, setFirstLoad] = useState(true);
  const {connectedDetectors, isError, isLoading, refetch} =
    useConnectedDetectors(connectedIds);
  const hasUnresolvedDetectors = connectedDetectors.length !== connectedIds.length;
  const allProjects = useAutomationFormValue('allProjects');
  const specificMonitors = useAutomationFormValue('specificMonitors');
  const initialMode = specificMonitors
    ? 'specific'
    : getInitialMonitorMode(connectedDetectors, allProjects);

  useEffect(() => {
    if (isLoading || isError || hasUnresolvedDetectors || !firstLoad) {
      return;
    }
    // oxlint-disable-next-line react/set-state-in-effect
    setFirstLoad(false);

    if (initialMode === 'allProjects') {
      form.setFieldValue('allProjects', true);
      return;
    }

    if (initialMode !== 'project') {
      return;
    }

    // Sync the derived selectedProjectIds to the form model so the field can read from it
    const selectedProjectIds =
      connectedDetectors
        ?.filter(detector => connectedIds.includes(detector.id))
        .map(d => d.projectId)
        .filter(defined) ?? [];
    if (selectedProjectIds.length > 0) {
      form.setFieldValue('projectIds', selectedProjectIds);
    }
  }, [
    connectedIds,
    connectedDetectors,
    form,
    firstLoad,
    hasUnresolvedDetectors,
    isError,
    isLoading,
    initialMode,
  ]);

  if (isLoading && firstLoad) {
    return (
      <WorkflowEngineContainer>
        <FormSection
          title={t('Source')}
          description={t(
            'Get alerted when new issues are detected or an issue changes state.'
          )}
        >
          <Placeholder width="100%" height="200px" />
        </FormSection>
      </WorkflowEngineContainer>
    );
  }

  // If we didn't resolve the detectors for whatever reason, display a loading error. If we used a
  // fallback, changing other parts of the alert could be modifying connected detectors without warning.
  if (firstLoad && (isError || hasUnresolvedDetectors)) {
    return (
      <WorkflowEngineContainer>
        <FormSection
          title={t('Source')}
          description={t(
            'Get alerted when new issues are detected or an issue changes state.'
          )}
        >
          <LoadingError onRetry={refetch} />
        </FormSection>
      </WorkflowEngineContainer>
    );
  }

  return <EditConnectedMonitorsContent initialMode={initialMode} />;
}

const DrawerContent = styled('div')`
  display: flex;
  flex-direction: column;
  gap: ${p => p.theme.space.xl};
  padding: ${p => p.theme.space.xl} ${p => p.theme.space['3xl']};
`;

const StyledSection = styled(FormSection)`
  margin-bottom: ${p => p.theme.space.lg};
`;
