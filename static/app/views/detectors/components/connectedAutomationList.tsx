import {Fragment} from 'react';
import styled from '@emotion/styled';
import {useQuery} from '@tanstack/react-query';

import {Button} from '@sentry/scraps/button';
import {Container} from '@sentry/scraps/layout';
import type {CursorHandler} from '@sentry/scraps/pagination';
import {Pagination} from '@sentry/scraps/pagination';
import {Table, type TableColumnConfig} from '@sentry/scraps/table';

import {ALL_ACCESS_PROJECTS} from 'sentry/components/pageFilters/constants';
import {Placeholder} from 'sentry/components/placeholder';
import {TimeAgoCell} from 'sentry/components/workflowEngine/gridCell/timeAgoCell';
import {t} from 'sentry/locale';
import type {Automation} from 'sentry/types/workflowEngine/automations';
import type {Detector} from 'sentry/types/workflowEngine/detectors';
import {selectJsonWithHeaders} from 'sentry/utils/api/apiOptions';
import {getPaginationProps, useGetPaginationCaption} from 'sentry/utils/pagination';
import {useOrganization} from 'sentry/utils/useOrganization';
import {ActionCell} from 'sentry/views/automations/components/automationListTable/actionCell';
import {AutomationTitleCell} from 'sentry/views/automations/components/automationListTable/automationTitleCell';
import {automationsApiOptions} from 'sentry/views/automations/hooks';
import {getAutomationActions} from 'sentry/views/automations/hooks/utils';

const DEFAULT_AUTOMATIONS_PER_PAGE = 10;

type Props = React.HTMLAttributes<HTMLDivElement> & {
  /**
   * If null, all automations will be fetched.
   */
  automationIds: Detector['workflowIds'] | null;
  cursor: string | undefined;
  onCursor: CursorHandler;
  connectedAutomationIds?: Set<string>;
  emptyMessage?: React.ReactNode;
  limit?: number | null;
  openInNewTab?: boolean;
  query?: string;
  toggleConnected?: (params: {automation: Automation}) => void;
};

function Skeletons({canEdit, numberOfRows}: {canEdit: boolean; numberOfRows: number}) {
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
          <Table.RowCell>
            <Placeholder height="20px" />
          </Table.RowCell>
          {canEdit && (
            <Table.RowCell>
              <Placeholder height="20px" />
            </Table.RowCell>
          )}
        </Table.Row>
      ))}
    </Fragment>
  );
}

export function ConnectedAutomationsList({
  automationIds,
  connectedAutomationIds,
  toggleConnected,
  emptyMessage = t('No alerts connected'),
  cursor,
  onCursor,
  limit = DEFAULT_AUTOMATIONS_PER_PAGE,
  query,
  openInNewTab,
  ...props
}: Props) {
  const getPaginationCaption = useGetPaginationCaption();
  const organization = useOrganization();
  const canEdit = Boolean(
    connectedAutomationIds && typeof toggleConnected === 'function'
  );

  const {data, isLoading, isError, isSuccess} = useQuery({
    ...automationsApiOptions(organization, {
      ids: automationIds ?? undefined,
      // Without a project filter the API only returns alerts in the user's member
      // projects and leaves out alerts that aren't connected to any monitor.
      projects: automationIds === null ? [ALL_ACCESS_PROJECTS] : undefined,
      limit: limit ?? undefined,
      cursor,
      query,
    }),
    select: selectJsonWithHeaders,
    enabled: automationIds === null || automationIds.length > 0,
  });

  const automations = data?.json;
  const pageLinks = data?.headers.Link;
  const totalCountInt = data?.headers['X-Hits'] ?? 0;

  const paginationCaption =
    isLoading || !automations || limit === null
      ? undefined
      : getPaginationCaption({
          cursor,
          limit,
          pageLength: automations.length,
          total: totalCountInt,
        });

  const columns: TableColumnConfig[] = [
    {key: 'name', width: '1fr'},
    {key: 'last-triggered', visible: {xl: true}, width: '200px'},
    {key: 'action-filters', visible: {sm: true}, width: '180px'},
    ...(canEdit ? [{key: 'connected', width: '140px'} satisfies TableColumnConfig] : []),
  ];

  return (
    <Container containerType="inline-size" {...props}>
      <StyledSimpleTable
        columns={columns}
        header={
          <Table.HeaderRow>
            <Table.HeaderCell>{t('Name')}</Table.HeaderCell>
            <Table.HeaderCell>{t('Last Triggered')}</Table.HeaderCell>
            <Table.HeaderCell>{t('Actions')}</Table.HeaderCell>
            {canEdit && <Table.HeaderCell />}
          </Table.HeaderRow>
        }
      >
        {isLoading && (
          <Skeletons
            canEdit={canEdit}
            numberOfRows={
              automationIds === null
                ? (limit ?? DEFAULT_AUTOMATIONS_PER_PAGE)
                : Math.min(automationIds?.length ?? 0, DEFAULT_AUTOMATIONS_PER_PAGE)
            }
          />
        )}
        {isError && <Table.Error />}
        {((isSuccess && automations?.length === 0) ||
          (automationIds !== null && automationIds.length === 0)) && (
          <Table.Empty>{emptyMessage}</Table.Empty>
        )}
        {isSuccess &&
          automations?.map(automation => (
            <Table.Row
              key={automation.id}
              variant={automation.enabled ? 'default' : 'faded'}
            >
              <Table.RowCell>
                <AutomationTitleCell
                  automation={automation}
                  openInNewTab={openInNewTab}
                />
              </Table.RowCell>
              <Table.RowCell>
                <TimeAgoCell date={automation.lastTriggered} />
              </Table.RowCell>
              <Table.RowCell>
                <ActionCell actions={getAutomationActions(automation)} />
              </Table.RowCell>
              {canEdit && (
                <Table.RowCell justify="end">
                  <Button onClick={() => toggleConnected?.({automation})} size="sm">
                    {connectedAutomationIds?.has(automation.id)
                      ? t('Disconnect')
                      : t('Connect')}
                  </Button>
                </Table.RowCell>
              )}
            </Table.Row>
          ))}
      </StyledSimpleTable>
      {limit && (
        <Pagination
          onCursor={onCursor}
          {...getPaginationProps(pageLinks)}
          caption={paginationCaption}
        />
      )}
    </Container>
  );
}

const StyledSimpleTable = styled(Table)`
  margin-bottom: ${p => p.theme.space.xl};
`;
