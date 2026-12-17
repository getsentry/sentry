import {Fragment, useCallback, useState} from 'react';
import styled from '@emotion/styled';
import {IconAdd} from '@sentry/icons/add';
import {IconEdit} from '@sentry/icons/edit';
import {useQuery, useQueryClient} from '@tanstack/react-query';

import {ProjectAvatar} from '@sentry/scraps/avatar';
import {Button} from '@sentry/scraps/button';
import {useDrawer} from '@sentry/scraps/drawer';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {Pagination} from '@sentry/scraps/pagination';
import {Table, type TableColumnConfig} from '@sentry/scraps/table';
import {toast} from '@sentry/scraps/toast';

import {ErrorBoundary} from 'sentry/components/errorBoundary';
import {LoadingError} from 'sentry/components/loadingError';
import {Placeholder} from 'sentry/components/placeholder';
import {DetailSection} from 'sentry/components/workflowEngine/ui/detailSection';
import {t, tct} from 'sentry/locale';
import type {Detector} from 'sentry/types/workflowEngine/detectors';
import {selectJsonWithHeaders} from 'sentry/utils/api/apiOptions';
import {getPaginationProps, useGetPaginationCaption} from 'sentry/utils/pagination';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useProjectFromId} from 'sentry/utils/useProjectFromId';
import {AutomationBuilderDrawerForm} from 'sentry/views/automations/components/automationBuilderDrawerForm';
import {ActionCell} from 'sentry/views/automations/components/automationListTable/actionCell';
import {AutomationTitleCell} from 'sentry/views/automations/components/automationListTable/automationTitleCell';
import {AutomationSearch} from 'sentry/views/automations/components/automationListTable/search';
import {automationsApiOptions} from 'sentry/views/automations/hooks';
import {getNoAlertWritePermissionTooltip} from 'sentry/views/automations/hooks/useCanEditAutomation';
import {getAutomationActions} from 'sentry/views/automations/hooks/utils';
import {ConnectAutomationsDrawer} from 'sentry/views/detectors/components/connectAutomationsDrawer';
import {useUpdateDetector} from 'sentry/views/detectors/hooks';
import {useCanEditDetectorWorkflowConnections} from 'sentry/views/detectors/utils/useCanEditDetector';
import {useIssueStreamDetectorsForProject} from 'sentry/views/detectors/utils/useIssueStreamDetectorsForProject';

const AUTOMATIONS_PER_PAGE = 5;

type Props = {detector: Detector};

interface AutomationsTableProps {
  detectorId: string;
  emptyMessage: React.ReactNode;
}

function Skeletons({numberOfRows}: {numberOfRows: number}) {
  return (
    <Fragment>
      {Array.from({length: numberOfRows}).map((_, index) => (
        <Table.Row key={index}>
          <Table.RowCell>
            <Placeholder height="20px" />
          </Table.RowCell>
          <Table.RowCell>
            <Placeholder height="20px" />
          </Table.RowCell>
        </Table.Row>
      ))}
    </Fragment>
  );
}

const AUTOMATIONS_COLUMNS: TableColumnConfig[] = [
  {key: 'name', width: '1fr'},
  {key: 'action-filters', width: {zero: '120px', sm: '180px'}},
];

function AutomationsTable({detectorId, emptyMessage}: AutomationsTableProps) {
  const getPaginationCaption = useGetPaginationCaption();
  const [cursor, setCursor] = useState<string | undefined>(undefined);
  const [searchQuery, setSearchQuery] = useState('');
  const onSearch = useCallback((query: string) => {
    setSearchQuery(query);
    setCursor(undefined);
  }, []);

  const org = useOrganization();
  const {data, isPending, isError, isSuccess} = useQuery({
    ...automationsApiOptions(org, {
      detector: [detectorId],
      limit: AUTOMATIONS_PER_PAGE,
      cursor,
      query: searchQuery || undefined,
    }),
    select: selectJsonWithHeaders,
  });

  const automations = data?.json;
  const pageLinks = data?.headers.Link;
  const totalCountInt = data?.headers['X-Hits'] ?? 0;

  const paginationCaption =
    isPending || !automations
      ? undefined
      : getPaginationCaption({
          cursor,
          limit: AUTOMATIONS_PER_PAGE,
          pageLength: automations.length,
          total: totalCountInt,
        });

  const table = (
    <Table
      columns={AUTOMATIONS_COLUMNS}
      header={
        <Table.HeaderRow>
          <Table.HeaderCell>{t('Name')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Actions')}</Table.HeaderCell>
        </Table.HeaderRow>
      }
    >
      {isPending && <Skeletons numberOfRows={AUTOMATIONS_PER_PAGE} />}
      {isError && <Table.Error />}
      {isSuccess && automations?.length === 0 && (
        <Table.Empty>
          {searchQuery ? t('No matching alerts found') : emptyMessage}
        </Table.Empty>
      )}
      {isSuccess &&
        automations?.map(automation => (
          <Table.Row
            key={automation.id}
            variant={automation.enabled ? 'default' : 'faded'}
          >
            <Table.RowCell>
              <AutomationTitleCell automation={automation} />
            </Table.RowCell>
            <Table.RowCell>
              <ActionCell actions={getAutomationActions(automation)} />
            </Table.RowCell>
          </Table.Row>
        ))}
    </Table>
  );

  return (
    <Container containerType="inline-size">
      <Stack gap="md">
        <AutomationSearch initialQuery={searchQuery} onSearch={onSearch} />
        {table}
      </Stack>
      <Pagination
        onCursor={setCursor}
        {...getPaginationProps(pageLinks)}
        caption={paginationCaption}
      />
    </Container>
  );
}

export function DetectorDetailsAutomations({detector}: Props) {
  const organization = useOrganization();
  const queryClient = useQueryClient();
  const {openDrawer, closeDrawer, isDrawerOpen} = useDrawer();
  const {mutate: updateDetector} = useUpdateDetector();
  const project = useProjectFromId({project_id: detector.projectId ?? undefined});
  const canEditWorkflowConnections = useCanEditDetectorWorkflowConnections({
    projectId: detector.projectId,
  });

  const {
    data: issueStreamDetectors,
    isError: issueStreamDetectorsError,
    refetch: refetchIssueStreamDetectors,
  } = useIssueStreamDetectorsForProject(detector.projectId);
  const issueStreamDetectorId = issueStreamDetectors?.[0]?.id;

  const setWorkflowIds = useCallback(
    (newWorkflowIds: string[]) => {
      toast.loading(t('Saving changes...'));
      updateDetector(
        {detectorId: detector.id, workflowIds: newWorkflowIds},
        {
          onSuccess: () => {
            toast.success(t('Connected alerts updated'));
            queryClient.invalidateQueries({
              queryKey: automationsApiOptions(organization).queryKey,
            });
          },
        }
      );
    },
    [detector.id, updateDetector, queryClient, organization]
  );

  const toggleDrawer = () => {
    if (isDrawerOpen) {
      closeDrawer();
      return;
    }

    openDrawer(
      () => (
        <ConnectAutomationsDrawer
          initialWorkflowIds={detector.workflowIds}
          setWorkflowIds={setWorkflowIds}
        />
      ),
      {ariaLabel: t('Connect Alerts')}
    );
  };

  const openCreateDrawer = () => {
    if (isDrawerOpen) {
      closeDrawer();
    }

    openDrawer(
      () => (
        <AutomationBuilderDrawerForm
          closeDrawer={closeDrawer}
          initialData={{detectorIds: [detector.id]}}
          onSuccess={() => {
            closeDrawer();
          }}
        />
      ),
      {ariaLabel: t('Create New Alert')}
    );
  };

  const permissionTooltipText = canEditWorkflowConnections
    ? undefined
    : getNoAlertWritePermissionTooltip();

  return (
    <Fragment>
      <DetailSection
        title={t('Connected Alerts')}
        trailingItems={
          <Flex gap="sm">
            <Button
              size="xs"
              icon={<IconAdd />}
              onClick={openCreateDrawer}
              disabled={!canEditWorkflowConnections}
              tooltipProps={{title: permissionTooltipText}}
            >
              {t('New Alert')}
            </Button>
            <Button
              size="xs"
              onClick={toggleDrawer}
              disabled={!canEditWorkflowConnections}
              tooltipProps={{title: permissionTooltipText}}
              icon={<IconEdit />}
            >
              {t('Edit Alerts')}
            </Button>
          </Flex>
        }
      >
        <ErrorBoundary mini>
          <AutomationsTable
            detectorId={detector.id}
            emptyMessage={
              project ? (
                <Stack gap="md" align="center">
                  <Button
                    size="sm"
                    onClick={toggleDrawer}
                    disabled={!canEditWorkflowConnections}
                    tooltipProps={{title: permissionTooltipText}}
                  >
                    {t('Connect Existing Alerts')}
                  </Button>
                  <Button
                    size="sm"
                    icon={<IconAdd />}
                    onClick={openCreateDrawer}
                    disabled={!canEditWorkflowConnections}
                    tooltipProps={{title: permissionTooltipText}}
                  >
                    {t('Create a New Alert')}
                  </Button>
                </Stack>
              ) : (
                t('No alerts connected')
              )
            }
          />
        </ErrorBoundary>
      </DetailSection>

      {issueStreamDetectorsError && (
        <LoadingError
          message={t('Error loading project alerts')}
          onRetry={refetchIssueStreamDetectors}
        />
      )}

      {issueStreamDetectorId && (
        <DetailSection
          title={t('Project Alerts')}
          description={
            project
              ? tct(
                  'Issues created by this monitor may also trigger alerts connected to [project].',
                  {
                    project: (
                      <InlineProjectName display="inline-flex" align="center" gap="xs">
                        <ProjectAvatar project={project} size={14} />
                        <strong>{project.slug}</strong>
                      </InlineProjectName>
                    ),
                  }
                )
              : undefined
          }
        >
          <ErrorBoundary mini>
            <AutomationsTable
              detectorId={issueStreamDetectorId}
              emptyMessage={t('No alerts connected to this project')}
            />
          </ErrorBoundary>
        </DetailSection>
      )}
    </Fragment>
  );
}

const InlineProjectName = styled(Flex)`
  vertical-align: bottom;
`;
